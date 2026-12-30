import psycopg

from gateway import cli
from gateway.errors import ApiError


def test_error_detail_includes_postgres_message_and_sqlstate():
    error = psycopg.errors.InsufficientPrivilege("permission denied for table orders")

    assert cli.error_detail(error) == ("SQLSTATE 42501: permission denied for table orders")


def test_error_detail_uses_api_error_message():
    error = ApiError(503, "management_unavailable", "Management storage is unavailable")

    assert cli.error_detail(error) == "Management storage is unavailable"
