from __future__ import annotations

import ssl
from collections.abc import Iterator, Mapping
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from ldap3 import DEREF_NEVER, NONE, SIMPLE, SUBTREE, Connection, Server, Tls
from ldap3.core.exceptions import LDAPException
from ldap3.core.results import (
    RESULT_INVALID_CREDENTIALS,
    RESULT_SIZE_LIMIT_EXCEEDED,
    RESULT_SUCCESS,
)
from ldap3.utils.conv import escape_filter_chars

from gateway.config import Settings
from gateway.errors import ApiError


@dataclass(frozen=True, slots=True)
class DirectoryUser:
    entry_uuid: str
    username: str


def _unavailable() -> ApiError:
    return ApiError(503, "directory_unavailable", "The administrator directory is unavailable.")


def _single_attribute(attributes: Mapping[str, Any], name: str) -> str | None:
    value = attributes.get(name)
    if isinstance(value, list) and len(value) == 1:
        value = value[0]
    return value if isinstance(value, str) and value else None


class Directory:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    @contextmanager
    def _connection(self, dn: str, password: str) -> Iterator[Connection]:
        settings = self._settings
        connection = None
        try:
            uri = urlsplit(settings.ldap_uri)
            host = uri.hostname
            if host is None or uri.scheme not in {"ldaps", "ldap"} or not dn or not password:
                raise _unavailable()
            secure = uri.scheme == "ldaps"
            tls = (
                None
                if settings.ldap_plaintext_enabled
                else Tls(validate=ssl.CERT_REQUIRED, ca_certs_file=settings.ldap_ca_file, sni=host)
            )
            server = Server(
                host=host,
                port=uri.port,
                use_ssl=secure,
                tls=tls,
                get_info=NONE,
                connect_timeout=settings.ldap_timeout_seconds,
            )
            connection = Connection(
                server=server,
                user=dn,
                password=password,
                authentication=SIMPLE,
                auto_referrals=False,
                auto_escape=False,  # All filter values are escaped explicitly below.
                read_only=True,
                receive_timeout=settings.ldap_timeout_seconds,
            )
            connection.open(read_server_info=False)
            if not secure and tls is not None and not connection.start_tls(read_server_info=False):
                raise _unavailable()
            yield connection
        except (LDAPException, OSError, ValueError):
            raise _unavailable() from None
        finally:
            if connection is not None:
                with suppress(LDAPException, OSError):
                    connection.unbind()

    @contextmanager
    def _lookup_connection(self) -> Iterator[Connection]:
        settings = self._settings
        with self._connection(settings.ldap_bind_dn, settings.ldap_bind_password) as connection:
            if not connection.bind(read_server_info=False):
                raise _unavailable()
            yield connection

    def _find(self, connection: Connection, username: str) -> tuple[str, DirectoryUser] | None:
        settings = self._settings
        attribute = settings.ldap_login_attribute  # Settings validates the attribute name.
        connection.search(
            settings.ldap_base_dn,
            f"({attribute}={escape_filter_chars(username)})",
            search_scope=SUBTREE,
            dereference_aliases=DEREF_NEVER,
            attributes=["entryUUID", attribute],
            size_limit=2,
            time_limit=settings.ldap_timeout_seconds,
        )
        result = (connection.result or {}).get("result")
        if result == RESULT_SIZE_LIMIT_EXCEEDED:
            return None  # The result cannot establish a unique identity.
        if result != RESULT_SUCCESS:
            raise _unavailable()
        entries = connection.response or []
        if any(entry.get("type") != "searchResEntry" for entry in entries):
            raise _unavailable()  # Never accept a partial result or follow referrals.
        if len(entries) != 1:
            return None
        entry = entries[0]
        attributes = {key.lower(): value for key, value in entry["attributes"].items()}
        uuid = _single_attribute(attributes, "entryuuid")
        canonical_name = _single_attribute(attributes, attribute.lower())
        dn = entry.get("dn")
        if not uuid or not canonical_name or not isinstance(dn, str) or not dn:
            return None
        return dn, DirectoryUser(entry_uuid=uuid, username=canonical_name)

    def find_user(self, username: str) -> DirectoryUser | None:
        if not username.strip():
            return None
        with self._lookup_connection() as lookup:
            entry = self._find(lookup, username)
            return entry[1] if entry is not None else None

    def authenticate(self, username: str, password: str) -> DirectoryUser | None:
        if not username.strip() or not password:
            return None  # Never allow LDAP's unauthenticated bind with an empty password.
        with self._lookup_connection() as lookup:
            entry = self._find(lookup, username)
            if entry is None:
                return None
            dn, user = entry
            with self._connection(dn, password) as connection:
                if not connection.bind(read_server_info=False):
                    if (connection.result or {}).get("result") == RESULT_INVALID_CREDENTIALS:
                        return None
                    raise _unavailable()
            # Refuse to authenticate the old UUID if the DN was reassigned during login.
            return user if self._find(lookup, username) == entry else None
