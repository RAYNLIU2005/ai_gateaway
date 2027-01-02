import json

from fastapi import APIRouter, Request
from sqlalchemy import text

from .. import schemas as s
from ..errors import ApiError
from .access import require
from .audit import event
from .dependencies import Editor, User
from .sessions import management_session, mutation

router = APIRouter(prefix="/settings")
READ = text("""
    SELECT jsonb_build_object('excluded_schemas',excluded_schemas,
      'excluded_prefixes',excluded_prefixes) AS catalog, options, updated_at
    FROM settings WHERE id=1
""")


@router.get("", response_model=s.GlobalSettings)
def read_settings(request: Request, admin: User):
    require(admin, "owner")
    with management_session(request) as session:
        return session.execute(READ).mappings().one()


@router.patch("", response_model=s.GlobalSettings)
def patch_settings(payload: s.SettingsPatch, request: Request, admin: Editor):
    require(admin, "owner")
    with mutation(request, admin) as session:
        row = session.execute(READ).mappings().one()
        rules = payload.catalog.model_dump() if payload.catalog else row["catalog"]
        options = {k: v for k, v in (row["options"] | payload.options).items() if v is not None}
        raw = json.dumps(options, ensure_ascii=False)
        if (
            len(raw.encode()) > 65536
            or session.execute(
                text("SELECT octet_length(CAST(:raw AS jsonb)::text)"), {"raw": raw}
            ).scalar_one()
            > 65536
        ):
            raise ApiError(422, "settings_too_large", "Settings exceed 64 KiB")
        if rules != row["catalog"] or json.dumps(options, sort_keys=True) != json.dumps(
            row["options"], sort_keys=True
        ):
            session.execute(
                text("""
                UPDATE settings SET excluded_schemas=:excluded_schemas,
                  excluded_prefixes=:excluded_prefixes, revision=revision+:increment,
                  options=CAST(:raw AS jsonb) WHERE id=1
            """),
                {**rules, "increment": int(rules != row["catalog"]), "raw": raw},
            )
            event(
                session,
                request,
                admin,
                "settings.updated",
                "settings",
                keys=sorted(payload.options),
                catalog_changed=rules != row["catalog"],
            )
        return session.execute(READ).mappings().one()
