import asyncio
from unittest.mock import Mock

import pytest

from gateway import main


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
