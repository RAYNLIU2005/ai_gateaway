from types import SimpleNamespace
from unittest.mock import Mock

from fastapi.routing import APIRoute

from gateway import main


class _SyncConnection:
    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def execute(self, _statement):
        return None


def ready_endpoint():
    app = main.create_app(Mock(ldap_plaintext_enabled=False))
    return app, next(
        route.endpoint
        for route in app.routes
        if isinstance(route, APIRoute) and route.path == "/readyz"
    )


def services():
    management = Mock()
    management.connection.return_value = _SyncConnection()
    business = Mock()
    return SimpleNamespace(
        settings=SimpleNamespace(management_schema="gateway"),
        management=management,
        execution=business,
    )


def test_readyz_checks_management_database_synchronously():
    app, endpoint = ready_endpoint()
    app.state.services = services()

    response = endpoint(SimpleNamespace(app=app))

    assert response == {"ok": True}
    app.state.services.execution.connection.assert_not_called()
