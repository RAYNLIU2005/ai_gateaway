import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from fastapi.routing import APIRoute

from gateway import main


class _SyncConnection:
    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, _statement):
        return None


class _AsyncConnection:
    def __init__(self, *, error=None):
        self.error = error
        self.execute = AsyncMock(side_effect=error)

    async def __aenter__(self):
        if self.error:
            raise self.error
        return self

    async def __aexit__(self, *_args):
        return False


def ready_endpoint():
    app = main.create_app(Mock(ldap_plaintext_enabled=False))
    return app, next(
        route.endpoint
        for route in app.routes
        if isinstance(route, APIRoute) and route.path == "/readyz"
    )


def services(business_connection):
    management = Mock()
    management.connection.return_value = _SyncConnection()
    business = Mock()
    business.connection.return_value = business_connection
    return SimpleNamespace(
        settings=SimpleNamespace(management_schema="gateway"),
        management=management,
        execution=business,
    )


def test_readyz_checks_business_database():
    app, endpoint = ready_endpoint()
    app.state.services = services(_AsyncConnection())

    response = asyncio.run(endpoint(SimpleNamespace(app=app)))

    assert response.status_code == 200
    assert response.body == b'{"ok":true}'


def test_readyz_returns_503_when_business_database_is_unavailable():
    app, endpoint = ready_endpoint()
    app.state.services = services(_AsyncConnection(error=main.psycopg.OperationalError()))

    response = asyncio.run(endpoint(SimpleNamespace(app=app)))

    assert response.status_code == 503
    assert response.body == b'{"ok":false}'
