import pytest

from gateway.execution.sql_policy import SqlPolicyError, inspect_sql, prepare_sql


@pytest.fixture
def orders():
    return frozenset({("sales", "orders")})


def test_select_with_bound_parameters_and_aggregates(orders):
    assert (
        inspect_sql(
            """
            SELECT region, pg_catalog.count(DISTINCT id),
                   coalesce(sum(quantity) FILTER (WHERE quantity > $1), 0),
                   count(*) AS total
            FROM sales.orders AS o
            WHERE o.region IN ($2, $3) AND o.quantity BETWEEN $1 AND 99
            GROUP BY region
            HAVING count(*) > $1
            ORDER BY total DESC NULLS LAST LIMIT $4 OFFSET 0
            """,
            4,
        )
        == orders
    )


def test_comments_and_literals_are_not_parsed_as_parameters(orders):
    assert inspect_sql("SELECT '$2;', $$ $3 $$, $1, $1 FROM Sales.Orders; -- $4\n", 1) == orders


def test_preserves_quoted_identifiers():
    assert inspect_sql('SELECT o.* FROM "Sales.Data"."Order" AS o', 0) == {("Sales.Data", "Order")}


def test_returns_each_direct_reference_from_nested_clauses():
    assert inspect_sql(
        """
        WITH unused AS (SELECT id FROM sales.customers),
             base(order_id) AS (SELECT id FROM sales.orders),
             scoped AS (SELECT order_id FROM base)
        SELECT b.order_id, (SELECT max(total) FROM sales.totals)
        FROM scoped AS b
        LEFT JOIN (SELECT id FROM sales.items) AS i ON i.id = b.order_id
        WHERE EXISTS (SELECT 1 FROM sales.flags AS f WHERE f.id = b.order_id)
          AND b.order_id IN (SELECT id FROM sales.approved)
          AND b.order_id = ANY (SELECT id FROM sales.approved)
        ORDER BY (SELECT min(id) FROM sales.ranks)
        """,
        0,
    ) == {
        ("sales", "customers"),
        ("sales", "orders"),
        ("sales", "totals"),
        ("sales", "items"),
        ("sales", "flags"),
        ("sales", "approved"),
        ("sales", "ranks"),
    }


def test_cte_shadowing_inherits_outer_scope_before_inner_cte_is_visible():
    assert inspect_sql(
        """
        WITH x AS (SELECT id FROM sales.orders)
        SELECT * FROM x
        JOIN (
            WITH x AS (SELECT x.id FROM x JOIN sales.items USING (id))
            SELECT x.id FROM x
        ) AS nested USING (id)
        JOIN sales.x USING (id)
        """,
        0,
    ) == {("sales", "orders"), ("sales", "items"), ("sales", "x")}


def test_safe_expressions_and_lateral_select(orders):
    assert (
        inspect_sql(
            """
            SELECT DISTINCT ON (o.id) o.id, CAST($1 AS bigint),
                   o.label::pg_catalog.text, lower(o.label),
                   CASE WHEN o.id IS NOT DISTINCT FROM $1 OR o.label IS NULL
                        THEN NULL ELSE abs(o.id + 1) END,
                   (o.label LIKE 'x%') IS TRUE, nullif(o.id, 0)
            FROM ONLY sales.orders o CROSS JOIN LATERAL (SELECT o.id) AS s
            ORDER BY o.id FETCH FIRST 2 ROWS ONLY
            """,
            1,
        )
        == orders
    )


@pytest.mark.parametrize(
    "sql",
    [
        "",
        "-- comment only",
        "SELECT FROM",
        "SELECT * FROM sales.orders; SELECT * FROM sales.items",
        "SELECT * FROM sales.orders\x00",
        "SELECT '\ud800' FROM sales.orders",
        "SELECT 1",
        "WITH x AS (SELECT 1) SELECT * FROM x",
        "SELECT * FROM orders",
        "SELECT * FROM warehouse.sales.orders",
        "SELECT * FROM sales.orders AS o JOIN o ON TRUE",
        "WITH x AS (SELECT * FROM x) SELECT * FROM sales.orders",
        "WITH x AS (SELECT * FROM y), y AS (SELECT * FROM sales.orders) SELECT * FROM x",
        "WITH x AS (SELECT * FROM sales.orders), x AS (SELECT 1) SELECT * FROM x",
        'WITH "X" AS (SELECT * FROM sales.orders) SELECT * FROM x',
        "SELECT * FROM (WITH x AS (SELECT * FROM sales.orders) SELECT * FROM x) a, x",
        "WITH RECURSIVE x AS (SELECT * FROM sales.orders) SELECT * FROM x",
        "SELECT * INTO new_orders FROM sales.orders",
        "SELECT * FROM sales.orders FOR UPDATE",
        "SELECT * FROM sales.orders WHERE EXISTS (SELECT id FROM sales.items FOR SHARE)",
        "WITH x AS (UPDATE sales.orders SET quantity = 0 RETURNING id) SELECT * FROM x",
        "UPDATE sales.orders SET quantity = 0",
        "CREATE VIEW sales.example AS SELECT * FROM sales.orders",
        "EXPLAIN SELECT * FROM sales.orders",
        "SET search_path TO sales",
        "SELECT set_config('application_name', 'example', true) FROM sales.orders",
        "SELECT current_setting('application_name') FROM sales.orders",
        "SELECT pg_catalog.pg_sleep(1) FROM sales.orders",
        "SELECT CURRENT_USER FROM sales.orders",
        "SELECT sales.report(id) FROM sales.orders",
        'SELECT "SUM"(id) FROM sales.orders',
        "SELECT sum(id) OVER () FROM sales.orders",
        "SELECT sum(id ORDER BY id) FROM sales.orders",
        "SELECT sum(id) FILTER (WHERE sales.is_active(id)) FROM sales.orders",
        "SELECT * FROM sales.orders, pg_catalog.generate_series(1, 2)",
        "SELECT * FROM sales.orders TABLESAMPLE SYSTEM (10)",
        "SELECT id::sales.order_id FROM sales.orders",
        "SELECT id::pg_catalog.regclass FROM sales.orders",
        "SELECT id::text FROM sales.orders",
        "SELECT id::numeric(10, 2) FROM sales.orders",
        "SELECT id::int[] FROM sales.orders",
        "SELECT id COLLATE sales.labels FROM sales.orders",
        "SELECT * FROM sales.orders WHERE id OPERATOR(sales.=) 1",
        "SELECT * FROM sales.orders ORDER BY id USING >",
        "SELECT * FROM sales.orders WHERE id OPERATOR(pg_catalog.=) 1",
        "SELECT * FROM sales.orders WHERE id OPERATOR(pg_catalog.=) "
        "ANY (SELECT id FROM sales.items)",
        "SELECT * FROM sales.orders NATURAL JOIN sales.items",
        "SELECT * FROM sales.orders UNION SELECT * FROM sales.items",
        "SELECT * FROM sales.orders, (VALUES (1)) AS x(id)",
        "SELECT o.tableoid FROM sales.orders AS o",
        "SELECT * FROM sales.orders, pg_catalog.pg_class",
        "SELECT * FROM information_schema.views",
        'SELECT * FROM "Information_Schema".tables',
        "SELECT * FROM warehouse.information_schema.tables",
        "SELECT * FROM pg_temp.orders",
        'SELECT * FROM "pg_temp_42".orders',
        "SELECT * FROM sales.orders FETCH FIRST 1 ROWS WITH TIES",
    ],
)
def test_rejects_unsupported_statements_and_forms(sql):
    with pytest.raises(SqlPolicyError):
        inspect_sql(sql, 0)


@pytest.mark.parametrize(
    ("sql", "parameter_count"),
    [
        ("SELECT $1 FROM sales.orders", 0),
        ("SELECT $1 FROM sales.orders", 2),
        ("SELECT $2 FROM sales.orders", 2),
        ("SELECT $0 FROM sales.orders", 1),
        ("SELECT '$1' FROM sales.orders", 1),
        ("SELECT $1 FROM sales.orders", -1),
        ("SELECT $1 FROM sales.orders", True),
        ("SELECT $1 FROM sales.orders", 1.0),
    ],
)
def test_rejects_parameter_count_and_index_mismatches(sql, parameter_count):
    with pytest.raises(SqlPolicyError):
        inspect_sql(sql, parameter_count)


def test_checks_parameter_references_in_nested_queries(orders):
    assert (
        inspect_sql(
            "WITH o AS (SELECT id FROM sales.orders WHERE id = $2) "
            "SELECT (SELECT $1::int), id FROM o LIMIT $3",
            3,
        )
        == orders
    )


def test_rejection_does_not_echo_input():
    sql = "SELECT * FROM sales.orders WHERE id = 1 sample_parse_error"
    with pytest.raises(SqlPolicyError, match="^SQL could not be parsed$") as exc:
        inspect_sql(sql, 0)
    assert "sample_parse_error" not in str(exc.value)
    assert exc.value.__suppress_context__


def test_prepared_query_disables_inheritance_without_renaming_ctes():
    from pglast import parse_sql

    result = prepare_sql(
        "WITH x AS (SELECT '部门', id FROM sales.orders WHERE id = $1) "
        "SELECT * FROM x JOIN sales.locations l ON l.id = x.id",
        1,
    )
    query = parse_sql(result.statement)[0].stmt
    assert result.references == {("sales", "orders"), ("sales", "locations")}
    assert not query.withClause.ctes[0].ctequery.fromClause[0].inh
    assert query.fromClause[0].larg.inh  # CTE references are unchanged.
    assert not query.fromClause[0].rarg.inh
    assert "部门" in result.statement and "$1" in result.statement
    assert "部门" not in repr(result)


def test_metadata_scans_are_rewritten_and_do_not_replace_business_authorization():
    prepared = prepare_sql(
        "SELECT c.column_name FROM information_schema.tables AS t "
        "JOIN information_schema.columns AS c USING (table_schema, table_name) "
        "JOIN sales.orders AS o ON o.id = $1",
        1,
    )
    assert prepared.metadata_views == {"tables", "columns"}
    assert prepared.references == {("sales", "orders")}
    assert prepared.statement.count("AS MATERIALIZED") == 2
    assert prepared.statement.count("$2") == 2  # Shared internal scope, after caller parameters.
    assert "ONLY sales.orders AS o" in prepared.statement


def test_user_cannot_reference_the_internal_metadata_scope():
    with pytest.raises(SqlPolicyError, match="parameter index"):
        prepare_sql("SELECT table_name FROM information_schema.tables WHERE table_name = $1", 0)


def test_metadata_scans_in_ctes_and_nested_queries_use_the_same_scope():
    prepared = prepare_sql(
        "WITH visible_metadata AS (SELECT table_schema FROM information_schema.tables) "
        "SELECT * FROM visible_metadata WHERE EXISTS "
        "(SELECT 1 FROM information_schema.tables AS t WHERE t.table_name = 'orders')",
        0,
    )
    assert not prepared.references
    assert prepared.metadata_views == {"tables"}
    assert prepared.statement.count("AS MATERIALIZED") == 2
    assert prepared.statement.count("$1") == 2


def test_inspection_views_share_server_parameter_and_preserve_direct_references():
    prepared = prepare_sql(
        "SELECT c.column_name FROM information_schema.warehouse_tables t "
        "JOIN information_schema.warehouse_columns c USING (table_schema, table_name) "
        "JOIN sales.orders o ON o.id = $1",
        1,
    )
    assert prepared.references == {("sales", "orders")}
    assert prepared.metadata_views == {"warehouse_tables", "warehouse_columns"}
    assert prepared.statement.count("$2") == 2
    assert prepared.statement.count("AS MATERIALIZED") == 2


@pytest.mark.parametrize("expr", ["label", "lower(label)::pg_catalog.text"])
def test_sample_requires_direct_text_cast(expr):
    with pytest.raises(SqlPolicyError):
        prepare_sql(f"SELECT pg_catalog.left({expr}, 513) FROM sales.orders", 0)


@pytest.mark.parametrize("limit", ["512", "514", "$1"])
def test_sample_requires_fixed_sentinel_width(limit):
    with pytest.raises(SqlPolicyError):
        prepare_sql(
            f"SELECT pg_catalog.left(label::pg_catalog.text, {limit}) FROM sales.orders",
            int(limit == "$1"),
        )
