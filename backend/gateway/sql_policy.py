"""Fail-closed syntactic policy using the pinned PostgreSQL 17 parser.

The executor must bind parameters out of band and parse the same SQL under the
same lexer settings (UTF-8, standard_conforming_strings=on), with search_path
fixed to pg_catalog. Direct relation scans are restricted to ONLY the named
relation. This is not PostgreSQL name/type resolution: approved objects and the
execution database must still be trusted, including view dependencies, column
types, and implicit behavior from casts, operators or extensions.
"""

from dataclasses import dataclass, field

from pglast import ast, enums, get_postgresql_version, parse_sql
from pglast.parser import ParseError
from pglast.stream import RawStream
from pglast.visitors import Visitor


class SqlPolicyError(ValueError):
    """The input is outside the gateway's supported read-only SQL subset."""


# Only these raw node types and populated fields are supported. Each allowed
# field is traversed, except WITH (which needs lexical scope) and metadata.
_FIELDS = {
    node: tuple(fields.split())
    for node, fields in {
        ast.SelectStmt: "distinctClause targetList fromClause whereClause groupClause "
        "havingClause sortClause limitOffset limitCount limitOption withClause",
        ast.WithClause: "ctes",
        ast.CommonTableExpr: "ctename aliascolnames ctematerialized ctequery",
        ast.RangeVar: "schemaname relname inh alias",
        ast.RangeSubselect: "lateral subquery alias",
        ast.JoinExpr: "jointype larg rarg usingClause join_using_alias quals alias",
        ast.Alias: "aliasname colnames",
        ast.ResTarget: "name val",
        ast.SortBy: "node sortby_dir sortby_nulls",
        ast.ColumnRef: "fields",
        ast.A_Star: "",
        ast.A_Const: "isnull val",
        ast.String: "sval",
        ast.Integer: "ival",
        ast.Float: "fval",
        ast.Boolean: "boolval",
        ast.ParamRef: "number",
        ast.A_Expr: "kind name lexpr rexpr",
        ast.BoolExpr: "boolop args",
        ast.NullTest: "arg nulltesttype",
        ast.BooleanTest: "arg booltesttype",
        ast.CaseExpr: "arg args defresult",
        ast.CaseWhen: "expr result",
        ast.CoalesceExpr: "args",
        ast.FuncCall: "funcname args agg_filter agg_star agg_distinct",
        ast.TypeCast: "arg typeName",
        ast.TypeName: "names",
        ast.SubLink: "subLinkType testexpr operName subselect",
    }.items()
}

# Some inactive fields are populated even on plain SQL by the PG17 parser.
_INACTIVE: dict[type[ast.Node], dict[str, object]] = {
    ast.SelectStmt: {"groupDistinct": False, "op": enums.SetOperation.SETOP_NONE, "all": False},
    ast.WithClause: {"recursive": False},
    ast.CommonTableExpr: {"cterecursive": False, "cterefcount": 0},
    ast.RangeVar: {"relpersistence": "p"},
    ast.JoinExpr: {"isNatural": False, "rtindex": 0},
    ast.NullTest: {"argisrow": False},
    ast.FuncCall: {
        "agg_within_group": False,
        "func_variadic": False,
        "funcformat": enums.CoercionForm.COERCE_EXPLICIT_CALL,
    },
    ast.TypeName: {"setof": False, "pct_type": False, "typemod": -1},
    ast.SubLink: {"subLinkId": 0},
}

_COMPARISONS = frozenset({"=", "<>", "<", "<=", ">", ">="})
_OPERATORS = {
    enums.A_Expr_Kind.AEXPR_OP: _COMPARISONS | {"+", "-", "*", "/", "%"},
    enums.A_Expr_Kind.AEXPR_DISTINCT: {"="},
    enums.A_Expr_Kind.AEXPR_NOT_DISTINCT: {"="},
    enums.A_Expr_Kind.AEXPR_NULLIF: {"="},
    enums.A_Expr_Kind.AEXPR_IN: {"=", "<>"},
    enums.A_Expr_Kind.AEXPR_LIKE: {"~~", "!~~"},
    enums.A_Expr_Kind.AEXPR_ILIKE: {"~~*", "!~~*"},
    enums.A_Expr_Kind.AEXPR_BETWEEN: {"BETWEEN"},
    enums.A_Expr_Kind.AEXPR_NOT_BETWEEN: {"NOT BETWEEN"},
}
_AGGREGATES = frozenset({"avg", "count", "max", "min", "sum"})
_SCALAR_FUNCTIONS = frozenset({"abs", "ceil", "floor", "length", "lower", "round", "upper"})
_CAST_TYPES = frozenset(
    {
        "bool",
        "date",
        "float4",
        "float8",
        "int2",
        "int4",
        "int8",
        "numeric",
        "text",
        "timestamp",
        "timestamptz",
        "varchar",
    }
)
_SYSTEM_COLUMNS = frozenset({"tableoid", "xmin", "cmin", "xmax", "cmax", "ctid"})
_METADATA_FIELDS = {
    "tables": ("table_schema", "table_name", "table_type"),
    "columns": (
        "table_schema",
        "table_name",
        "column_name",
        "ordinal_position",
        "data_type",
        "is_nullable",
    ),
}


def _check_fields(node: ast.Node) -> None:
    allowed = _FIELDS.get(type(node))
    if allowed is None:
        raise SqlPolicyError("Unsupported SQL syntax")
    inactive = _INACTIVE.get(type(node), {})
    for name in node:
        if name == "location" or name in allowed:
            continue
        value = getattr(node, name)
        if value is not None and (name not in inactive or value != inactive[name]):
            raise SqlPolicyError("Unsupported SQL clause or option")


def _name_parts(parts: tuple[ast.Node, ...] | None) -> tuple[str, ...]:
    if not parts:
        raise SqlPolicyError("Unsupported SQL name")
    names: list[str] = []
    for part in parts:
        if not isinstance(part, ast.String):
            raise SqlPolicyError("Unsupported SQL name")
        name = part.sval
        if not isinstance(name, str):
            raise SqlPolicyError("Unsupported SQL name")
        names.append(name)
    return tuple(names)


def _check_column(node: ast.ColumnRef, *, projection: bool) -> None:
    fields = node.fields
    if not fields or len(fields) > 3:
        raise SqlPolicyError("Unsupported column reference")
    if type(fields[-1]) is ast.A_Star:
        if not projection:
            raise SqlPolicyError("Wildcard is only permitted as a SELECT target")
        if len(fields) > 1:
            _name_parts(fields[:-1])
    elif _name_parts(fields)[-1] in _SYSTEM_COLUMNS:
        raise SqlPolicyError("System columns are not permitted")


def _check_function(node: ast.FuncCall) -> None:
    name = _name_parts(node.funcname)
    if len(name) != 1 and not (len(name) == 2 and name[0] == "pg_catalog"):
        raise SqlPolicyError("Only allowlisted pg_catalog functions are permitted")
    function = name[-1]
    if function not in _AGGREGATES and function not in _SCALAR_FUNCTIONS:
        raise SqlPolicyError("Only allowlisted pg_catalog functions are permitted")
    if (node.agg_distinct or node.agg_filter is not None) and function not in _AGGREGATES:
        raise SqlPolicyError("Unsupported function modifier")
    if node.agg_star and function != "count":
        raise SqlPolicyError("Only count accepts a wildcard argument")


def _check_sublink(node: ast.SubLink) -> None:
    if type(node.subselect) is not ast.SelectStmt:
        raise SqlPolicyError("Only SELECT subqueries are permitted")
    match node.subLinkType:
        case enums.SubLinkType.ANY_SUBLINK | enums.SubLinkType.ALL_SUBLINK:
            # A missing operator represents IN (implicit equality).
            if node.operName is not None:
                name = _name_parts(node.operName)
                if len(name) != 1 or name[0] not in _COMPARISONS:
                    raise SqlPolicyError("Unsupported subquery operator")
        case enums.SubLinkType.EXISTS_SUBLINK | enums.SubLinkType.EXPR_SUBLINK:
            if node.operName is not None or node.testexpr is not None:
                raise SqlPolicyError("Unsupported subquery comparison")
        case _:
            raise SqlPolicyError("Unsupported subquery form")


class _Inspector:
    def __init__(self, parameter_count: int) -> None:
        self.parameter_count = parameter_count
        self.parameters: set[int] = set()
        self.relations: set[tuple[str, str]] = set()
        self.metadata_ranges: list[ast.RangeVar] = []
        self.range_vars: list[ast.RangeVar] = []

    def _cte_scope(self, with_clause: ast.WithClause, visible: frozenset[str]) -> frozenset[str]:
        _check_fields(with_clause)
        local: set[str] = set()
        for cte in with_clause.ctes:
            _check_fields(cte)
            if cte.ctename in local:
                raise SqlPolicyError("Duplicate CTE name")
            if type(cte.ctequery) is not ast.SelectStmt:
                raise SqlPolicyError("Only SELECT CTEs are permitted")
            if cte.aliascolnames is not None:
                _name_parts(cte.aliascolnames)
            # A nonrecursive CTE can see outer CTEs and earlier siblings,
            # but does not shadow an outer name until after its own body.
            self.walk(cte.ctequery, visible)
            local.add(cte.ctename)
            visible = visible | {cte.ctename}
        return visible

    def walk(self, value: object, visible: frozenset[str], *, projection: bool = False) -> None:
        if isinstance(value, tuple):
            for element in value:
                self.walk(element, visible, projection=projection)
            return
        if value is None or isinstance(value, (str, int)):
            return
        if not isinstance(value, ast.Node):
            raise SqlPolicyError("Unsupported SQL syntax")
        _check_fields(value)

        match value:
            case ast.SelectStmt():
                if value.limitOption not in (
                    enums.LimitOption.LIMIT_OPTION_DEFAULT,
                    enums.LimitOption.LIMIT_OPTION_COUNT,
                ):
                    raise SqlPolicyError("Unsupported SELECT limit option")
                if value.withClause is not None:
                    visible = self._cte_scope(value.withClause, visible)
            case ast.WithClause() | ast.CommonTableExpr():
                raise SqlPolicyError("Unsupported CTE context")
            case ast.RangeVar():
                schema = value.schemaname
                if schema is None:
                    if value.relname not in visible:
                        raise SqlPolicyError("Tables and views must be schema-qualified")
                elif schema == "information_schema" and value.relname in _METADATA_FIELDS:
                    self.metadata_ranges.append(value)
                elif schema.lower().startswith("pg_") or schema.lower() == "information_schema":
                    raise SqlPolicyError("System schemas are not permitted")
                else:
                    self.relations.add((schema, value.relname))
                    self.range_vars.append(value)
            case ast.RangeSubselect():
                if type(value.subquery) is not ast.SelectStmt:
                    raise SqlPolicyError("Only SELECT subqueries are permitted")
            case ast.ColumnRef():
                _check_column(value, projection=projection)
            case ast.ParamRef():
                if not 1 <= value.number <= self.parameter_count:
                    raise SqlPolicyError("SQL parameter index does not match the supplied count")
                self.parameters.add(value.number)
            case ast.A_Expr():
                operators = _OPERATORS.get(value.kind)
                name = _name_parts(value.name)
                if operators is None or len(name) != 1 or name[0] not in operators:
                    raise SqlPolicyError("Unsupported SQL operator")
            case ast.SubLink():
                _check_sublink(value)
            case ast.FuncCall():
                _check_function(value)
            case ast.TypeName():
                # PostgreSQL can search a temporary schema for unqualified type
                # names even when search_path only names pg_catalog. The grammar
                # itself qualifies some keywords (e.g. integer -> pg_catalog.int4).
                names = _name_parts(value.names)
                if len(names) != 2 or names[0] != "pg_catalog" or names[1] not in _CAST_TYPES:
                    raise SqlPolicyError("Unsupported SQL cast type")

        for field_name in _FIELDS[type(value)]:
            if field_name != "withClause":  # Traversed separately in declaration order above.
                self.walk(
                    getattr(value, field_name),
                    visible,
                    projection=type(value) is ast.ResTarget and field_name == "val",
                )


def _parse(sql: str, parameter_count: int) -> tuple[ast.SelectStmt, _Inspector]:
    """Validate all direct table/view references in one supported read-only SELECT.

    Every supplied parameter slot must appear at least once; slots may be
    repeated and appear in any order. Rejection messages omit SQL and values.
    """
    if type(parameter_count) is not int or parameter_count < 0:
        raise SqlPolicyError("Invalid SQL parameter count")
    if not isinstance(sql, str) or "\x00" in sql:
        raise SqlPolicyError("Invalid SQL text")
    if get_postgresql_version()[0] != 17:
        raise SqlPolicyError("Unsupported PostgreSQL parser version")
    try:
        statements = parse_sql(sql)
        if len(statements) != 1 or type(statements[0].stmt) is not ast.SelectStmt:
            raise SqlPolicyError("Exactly one SELECT is required")
        inspector = _Inspector(parameter_count)
        inspector.walk(statements[0].stmt, frozenset())
    except (ParseError, UnicodeError):
        raise SqlPolicyError("SQL could not be parsed") from None
    except RecursionError:
        raise SqlPolicyError("SQL nesting is too deep") from None

    if len(inspector.parameters) != parameter_count:
        raise SqlPolicyError("SQL parameter references do not match the supplied count")
    if not (inspector.relations or inspector.metadata_ranges):
        raise SqlPolicyError("At least one schema-qualified table or view is required")
    return statements[0].stmt, inspector


def inspect_sql(sql: str, parameter_count: int) -> frozenset[tuple[str, str]]:
    """Return direct business relations that require individual grants."""
    _, inspector = _parse(sql, parameter_count)
    return frozenset(inspector.relations)


@dataclass(frozen=True, slots=True)
class PreparedQuery:
    references: frozenset[tuple[str, str]]
    statement: str = field(repr=False)
    metadata_views: frozenset[str]


class _ScopeMetadata(Visitor):
    """Replace catalog references with a fixed projection over the bound grant scope."""

    def __init__(self, ranges: list[ast.RangeVar], scope_parameter: int) -> None:
        self.remaining = {id(node) for node in ranges}
        self.scans = {
            name: self._scan(name, scope_parameter) for name in {n.relname for n in ranges}
        }

    @staticmethod
    def _scan(name: str, scope_parameter: int) -> ast.SelectStmt:
        fields = ", ".join(f"source.{field}" for field in _METADATA_FIELDS[name])
        # A MATERIALIZED fence prevents user expressions from being pushed below the
        # grant filter. Names are compared bytewise, not with database collation.
        # The interpolated text contains only fixed identifiers and an internal slot number.
        scan = parse_sql(f"""
            WITH visible_metadata AS MATERIALIZED (
                SELECT {fields}
                FROM information_schema.{name} AS source
                WHERE EXISTS (
                    SELECT 1 FROM pg_catalog.jsonb_to_recordset(${scope_parameter}::pg_catalog.jsonb)
                        AS allowed(table_schema pg_catalog.text, table_name pg_catalog.text)
                    WHERE source.table_schema::pg_catalog.text COLLATE pg_catalog."C" = allowed.table_schema
                      AND source.table_name::pg_catalog.text COLLATE pg_catalog."C" = allowed.table_name
                )
            )
            SELECT * FROM visible_metadata
        """)[0].stmt
        assert isinstance(scan, ast.SelectStmt)
        return scan

    def visit_RangeVar(self, ancestors: object, node: ast.RangeVar) -> ast.RangeSubselect | None:
        if id(node) not in self.remaining:
            return None
        self.remaining.remove(id(node))
        return ast.RangeSubselect(
            lateral=False,
            subquery=self.scans[node.relname],
            alias=node.alias if node.alias is not None else ast.Alias(aliasname=node.relname),
        )


def prepare_sql(sql: str, parameter_count: int) -> PreparedQuery:
    """Disable inherited scans, scope metadata and verify the emitted SQL round trip."""
    query, inspector = _parse(sql, parameter_count)
    for relation in inspector.range_vars:
        relation.inh = False
    try:
        if inspector.metadata_ranges:
            scope = _ScopeMetadata(inspector.metadata_ranges, parameter_count + 1)
            scope(query)
            if scope.remaining:
                raise SqlPolicyError("Metadata references could not be safely scoped")
        statement = RawStream()(query)
        rendered = parse_sql(statement)
        if len(rendered) != 1 or rendered[0].stmt != query:
            raise SqlPolicyError("SQL cannot be safely normalized")
    except (ParseError, UnicodeError, RecursionError, NotImplementedError, TypeError):
        raise SqlPolicyError("SQL cannot be safely normalized") from None
    return PreparedQuery(
        frozenset(inspector.relations),
        statement,
        frozenset(node.relname for node in inspector.metadata_ranges),
    )
