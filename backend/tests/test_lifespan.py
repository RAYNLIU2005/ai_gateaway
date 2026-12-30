import asyncio
from types import SimpleNamespace
from typing import cast
from unittest.mock import AsyncMock, Mock

import pytest

from gateway import main
from gateway.config import Settings


def test_lifespan_releases_management_on_partial_startup(monkeypatch):
    management = Mock()
    monkeypatch.setattr(main, "management_pool", lambda _: management)
    monkeypatch.setattr(main, "execution_pool", Mock(side_effect=RuntimeError("fixture failure")))
    app = main.create_app(Mock(ldap_plaintext_enabled=False))

    async def run():
        async with app.router.lifespan_context(app):
            pytest.fail("partial startup should fail")

    with pytest.raises(RuntimeError, match="fixture failure"):
        asyncio.run(run())
    management.close.assert_called_once_with()


def test_lifespan_does_not_wait_for_business_pool(monkeypatch):
    config = cast(
        Settings,
        SimpleNamespace(
            ldap_plaintext_enabled=False,
            feishu_mapping_secrets={},
            management_schema="gateway",
            feishu_tenant_key="tenant",
            execution_concurrency=1,
        ),
    )
    management = Mock()
    business = Mock()
    business.open = AsyncMock()
    business.close = AsyncMock()
    orm = Mock()

    async def idle_worker(*args):
        stop = next(arg for arg in args if isinstance(arg, asyncio.Event))
        await stop.wait()

    monkeypatch.setattr(main, "management_pool", lambda _: management)
    monkeypatch.setattr(main, "execution_pool", lambda _: business)
    monkeypatch.setattr(main, "management_engine", lambda _: orm)
    monkeypatch.setattr(main, "verify_management_tenant", Mock())
    monkeypatch.setattr(main.catalog, "run", idle_worker)
    monkeypatch.setattr(main.sql_retention, "run", idle_worker)
    monkeypatch.setattr(main.oa_approvals, "run", idle_worker)
    monkeypatch.setattr(main.regex_oa, "run", idle_worker)

    app = main.create_app(config)

    async def run():
        async with app.router.lifespan_context(app):
            pass

    asyncio.run(run())

    business.open.assert_awaited_once_with()
