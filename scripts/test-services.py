#!/usr/bin/env python3
"""Run a command with disposable PostgreSQL and loopback LDAPS/LDAP test fixtures.

Requires a non-root user, PostgreSQL, OpenLDAP (with MDB), and openssl.
PG_BIN, SLAPD, and LDAP_SCHEMA_DIR override native installation discovery.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import os
import re
import secrets
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack, closing, suppress
from pathlib import Path

HOST = "127.0.0.1"
LDAP_HOMEBREW = Path("/opt/homebrew/opt/openldap")
SCHEMAS = ("core.schema", "cosine.schema", "inetorgperson.schema")
SUFFIX = "dc=gateway,dc=test"
BASE_DN = f"ou=people,{SUFFIX}"
BIND_DN = f"cn=lookup,{SUFFIX}"
PG_TOOLS = ("initdb", "postgres", "pg_ctl", "psql")
PG_ROLES = (
    ("MANAGEMENT", "gw_management_app", "gw_management"),
    ("MIGRATION", "gw_migrator", "gw_management"),
    ("EXECUTION", "gw_reader", "gw_business"),
    ("BUSINESS_OWNER", "gw_business_owner", "gw_business"),
)


class FixtureError(RuntimeError):
    pass


class Interrupted(Exception):
    pass


class Shutdown:
    signum: int | None = None

    def request(self, signum: int, _frame: object) -> None:
        # Defer raising until any just-created subprocess has been registered for cleanup.
        self.signum = self.signum or signum

    def check(self) -> None:
        if self.signum is not None:
            raise Interrupted(self.signum)


def executable(name: str | Path) -> Path:
    found = shutil.which(str(name))
    if not found:
        raise FixtureError(f"executable not found: {name}")
    return Path(found).absolute()


def postgres_bin() -> Path:
    if override := os.environ.get("PG_BIN"):
        return Path(override).expanduser().absolute()
    directories = [Path(directory) for directory in os.get_exec_path()]
    if initdb := shutil.which("initdb"):
        directories.append(Path(initdb).resolve().parent)
    if sys.platform == "darwin":
        directories += [
            directory
            for prefix in (Path("/opt/homebrew/opt"), Path("/usr/local/opt"))
            for directory in (
                prefix / "postgresql/bin",
                *sorted(prefix.glob("postgresql@*/bin"), reverse=True),
            )
        ]
    else:
        directories += sorted(Path("/usr/lib/postgresql").glob("*/bin"), reverse=True)
        directories += sorted(Path("/usr").glob("pgsql-*/bin"), reverse=True)
    for directory in directories:
        if all(shutil.which(str(directory.absolute() / name)) for name in PG_TOOLS):
            return directory.absolute()
    raise FixtureError("PostgreSQL server tools not found; add their bin to PATH or set PG_BIN")


def private_postgres_bin(root: Path, bin_dir: Path) -> Path:
    keg = bin_dir.resolve().parent
    bundled_share = keg / "share/postgresql"
    bundled_lib = keg / "lib/postgresql"
    pg_config = bin_dir / "pg_config"
    if not (
        sys.platform == "darwin"
        and pg_config.is_file()
        and (bundled_share / "postgres.bki").is_file()
        and (bundled_lib / "plpgsql.dylib").is_file()
    ):
        return bin_dir

    bindir, share, lib = map(
        Path, checked([pg_config, "--bindir", "--sharedir", "--pkglibdir"]).splitlines()
    )
    if all(
        path.is_file()
        for path in (
            share / "postgres.bki",
            share / "timezonesets/Default",
            lib / "plpgsql.dylib",
        )
    ):
        return bin_dir

    # Some Homebrew bottles have a complete keg but a broken global share/lib layout.
    # Recreate the compiled relative layout under the temp root. initdb -L alone
    # cannot fix the server's own timezone and library lookups. Use real binaries
    # (not symlinks) so PostgreSQL resolves its paths relative to the temporary tree.
    prefix = Path(os.path.commonpath([bindir, share, lib]))
    private_prefix = root / "postgres-install"
    local_bin = private_prefix / bindir.relative_to(prefix)
    local_bin.mkdir(parents=True)
    for name in ("initdb", "postgres", "pg_ctl", "psql"):
        shutil.copy2(executable(bin_dir / name), local_bin / name)
    for target, source in ((share, bundled_share), (lib, bundled_lib)):
        path = private_prefix / target.relative_to(prefix)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.symlink_to(source, target_is_directory=True)
    return local_bin


def ldap_paths() -> tuple[Path, Path]:
    homebrew_slapd = LDAP_HOMEBREW / "libexec/slapd"
    slapd = executable(
        os.environ.get("SLAPD") or (str(homebrew_slapd) if homebrew_slapd.is_file() else "slapd")
    )
    if schema_dir := os.environ.get("LDAP_SCHEMA_DIR"):
        candidates = [Path(schema_dir).expanduser().absolute()]
    else:
        prefix = slapd.parent.parent
        candidates = [
            prefix / "etc/openldap/schema",
            prefix / "etc/ldap/schema",
            Path("/opt/homebrew/etc/openldap/schema"),
            Path("/etc/ldap/schema"),
            Path("/etc/openldap/schema"),
        ]
    for directory in candidates:
        if all((directory / name).is_file() for name in SCHEMAS):
            return slapd, directory
    raise FixtureError(f"set LDAP_SCHEMA_DIR to a directory containing {', '.join(SCHEMAS)}")


def checked(
    args: list[str | Path],
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    text: str | None = None,
    quiet_error: bool = False,
) -> str:
    result = subprocess.run(
        args,
        cwd=cwd,
        env=env,
        input=text,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        check=False,
    )
    if result.returncode:
        detail = "" if quiet_error else f":\n{result.stdout.strip()}"
        raise FixtureError(f"{Path(args[0]).name} failed ({result.returncode}){detail}")
    return result.stdout


def reserve_port() -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.bind((HOST, 0))
    except BaseException:
        sock.close()
        raise
    return sock


def stop_process(process: subprocess.Popen[bytes], signum: int = signal.SIGTERM) -> None:
    if process.poll() is not None:
        return
    with suppress(ProcessLookupError):
        os.killpg(process.pid, signum)
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        with suppress(ProcessLookupError):
            os.killpg(process.pid, signal.SIGKILL)
        process.wait()


def stop_postgres(pg_ctl: Path, data: Path, process: subprocess.Popen[bytes]) -> None:
    if process.poll() is None:
        # pg_ctl requests a fast shutdown from the postmaster, using only our data directory.
        with suppress(OSError, subprocess.TimeoutExpired):
            subprocess.run(
                [pg_ctl, "-D", data, "-m", "fast", "-t", "5", "-w", "stop"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=6,
                check=False,
            )
        stop_process(process)


def start_server(
    args: list[str | Path], log: Path, *, env: dict[str, str] | None = None
) -> subprocess.Popen[bytes]:
    with log.open("wb") as output:
        return subprocess.Popen(
            args,
            cwd=log.parent,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=output,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )


def check_startup(
    process: subprocess.Popen[bytes], log: Path, deadline: float, shutdown: Shutdown
) -> None:
    shutdown.check()
    error = process.poll()
    if error is not None or time.monotonic() >= deadline:
        reason = f"exited ({error})" if error is not None else "did not become ready"
        raise FixtureError(f"{log.stem} {reason}:\n{log.read_text(errors='replace')[-3000:]}")


def start_postgres(
    stack: ExitStack, root: Path, reservation: socket.socket, shutdown: Shutdown
) -> dict[str, str]:
    bin_dir = private_postgres_bin(root, postgres_bin())
    initdb, postgres, pg_ctl, psql = (executable(bin_dir / name) for name in PG_TOOLS)
    # Do not let a developer's libpq settings or psqlrc redirect bootstrap connections.
    env = {name: value for name, value in os.environ.items() if not name.startswith("PG")}
    port = reservation.getsockname()[1]
    data = root / "pgdata"
    bootstrap_password = secrets.token_hex(24)
    pwfile = root / "initdb-password"
    pwfile.write_text(bootstrap_password + "\n", encoding="ascii")
    checked(
        [
            initdb,
            "-D",
            data,
            "-U",
            "postgres",
            "--locale=C",
            "--encoding=UTF8",
            "--auth=scram-sha-256",
            "--pwfile",
            pwfile,
            "--no-instructions",
        ],
        env=env,
    )
    pwfile.unlink()
    shutdown.check()
    log = root / "postgres.log"
    reservation.close()
    process = start_server(
        [
            postgres,
            "-D",
            data,
            "-h",
            HOST,
            "-p",
            str(port),
            "-c",
            "unix_socket_directories=",
            "-c",
            "log_min_error_statement=panic",
        ],
        log,
        env=env,
    )
    stack.callback(stop_postgres, pg_ctl, data, process)
    cli = [psql, "-Xwq", "-v", "ON_ERROR_STOP=1", "-h", HOST, "-p", str(port)]
    bootstrap = [*cli, "-U", "postgres", "-d", "postgres"]
    admin_env = dict(env, PGPASSWORD=bootstrap_password, PGCONNECT_TIMEOUT="2")
    deadline = time.monotonic() + 15
    while True:
        check_startup(process, log, deadline, shutdown)
        probe = subprocess.run(
            [*bootstrap, "-c", "SELECT 1"],
            env=admin_env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=3,
            check=False,
        )
        if probe.returncode == 0:
            break
        time.sleep(0.1)

    passwords = {role: secrets.token_hex(24) for _, role, _ in PG_ROLES}
    roles = "\n".join(
        f"CREATE ROLE {role} LOGIN PASSWORD '{password}';" for role, password in passwords.items()
    )
    # Role names are constants and passwords are fresh hex, not caller-supplied SQL.
    checked(
        bootstrap,
        env=admin_env,
        text=roles
        + """
CREATE DATABASE gw_management OWNER gw_migrator;
CREATE DATABASE gw_management_public OWNER gw_migrator;
CREATE DATABASE gw_management_owned OWNER gw_migrator;
CREATE DATABASE gw_business OWNER gw_business_owner;
REVOKE ALL ON DATABASE gw_management, gw_management_public, gw_management_owned, gw_business, postgres, template1 FROM PUBLIC;
GRANT CONNECT ON DATABASE gw_management, gw_management_public, gw_management_owned TO gw_management_app, gw_migrator;
GRANT CONNECT ON DATABASE gw_business TO gw_reader, gw_business_owner;
""",
        quiet_error=True,
    )
    checked(
        [*cli, "-U", "gw_business_owner", "-d", "gw_business"],
        env=dict(env, PGPASSWORD=passwords["gw_business_owner"], PGCONNECT_TIMEOUT="2"),
        text="""
BEGIN;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
CREATE SCHEMA pilot;
CREATE TABLE pilot.orders (id integer PRIMARY KEY, label text NOT NULL);
INSERT INTO pilot.orders VALUES (1, 'alpha'), (2, 'beta'), (3, 'gamma');
CREATE VIEW pilot.order_summary AS SELECT id, label FROM pilot.orders;
CREATE TABLE pilot.denied (id integer PRIMARY KEY, label text NOT NULL);
INSERT INTO pilot.denied VALUES (1, 'denied');
GRANT USAGE ON SCHEMA pilot TO gw_reader;
GRANT SELECT ON pilot.orders, pilot.order_summary, pilot.denied TO gw_reader;
COMMIT;
""",
    )
    return {
        f"GATEWAY_TEST_{label}_DSN": f"postgresql://{role}:{passwords[role]}@{HOST}:{port}/{db}"
        for label, role, db in PG_ROLES
    }


def ldap_quote(path: Path) -> str:
    return '"' + str(path).replace("\\", "\\\\").replace('"', '\\"') + '"'


def slapd_mdb(slapd: Path) -> str:
    version = checked([slapd, "-VVV"])
    if re.search(r"(?m)^\s*mdb\s*$", version.partition("Included static backends:")[2]):
        return ""
    # Linux distributions can package MDB as a loadable back end (e.g. Debian/Ubuntu).
    prefix = slapd.parent.parent
    directories = (
        prefix / "libexec/openldap",
        prefix / "lib/openldap",
        prefix / "lib/ldap",
        prefix / "lib64/openldap",
        prefix / "lib64/ldap",
        Path("/usr/lib/ldap"),
        Path("/usr/lib/openldap"),
        Path("/usr/lib64/openldap"),
    )
    for directory in directories:
        for filename in ("back_mdb.so", "back_mdb.la", "back_mdb.dylib"):
            if (module := directory / filename).is_file():
                return f"moduleload {ldap_quote(module)}\n"
    raise FixtureError("slapd has no static MDB backend or installed back_mdb module")


def make_certificates(directory: Path) -> None:
    openssl = executable("openssl")
    config = directory / "tls.cnf"
    config.write_text(
        """[req]
 distinguished_name = subject
 [subject]
 [ca]
 basicConstraints = critical,CA:TRUE,pathlen:0
 keyUsage = critical,keyCertSign,cRLSign
 subjectKeyIdentifier = hash
 [server]
 basicConstraints = critical,CA:FALSE
 keyUsage = critical,digitalSignature,keyEncipherment
 extendedKeyUsage = serverAuth
 subjectAltName = IP:127.0.0.1,DNS:localhost
""",
        encoding="ascii",
    )
    request = [
        openssl,
        "req",
        "-new",
        "-newkey",
        "rsa:2048",
        "-nodes",
        "-sha256",
        "-config",
        config,
    ]
    checked(
        [
            *request,
            "-x509",
            "-days",
            "2",
            "-extensions",
            "ca",
            "-subj",
            "/CN=Gateway Test CA",
            "-keyout",
            "ca.key",
            "-out",
            "ca.pem",
        ],
        cwd=directory,
    )
    checked(
        [
            *request,
            "-subj",
            "/CN=localhost",
            "-keyout",
            "server.key",
            "-out",
            "server.csr",
        ],
        cwd=directory,
    )
    checked(
        [
            openssl,
            "x509",
            "-req",
            "-days",
            "2",
            "-sha256",
            "-in",
            "server.csr",
            "-CA",
            "ca.pem",
            "-CAkey",
            "ca.key",
            "-CAcreateserial",
            "-extfile",
            config,
            "-extensions",
            "server",
            "-out",
            "server.pem",
        ],
        cwd=directory,
    )
    (directory / "ca.key").unlink()


def password_hash(password: str) -> str:
    # OpenLDAP's built-in SSHA format for disposable accounts only.
    salt = secrets.token_bytes(8)
    digest = hashlib.sha1(password.encode("ascii") + salt, usedforsecurity=False).digest()
    return "{SSHA}" + base64.b64encode(digest + salt).decode("ascii")


def start_ldap(
    stack: ExitStack,
    root: Path,
    reservation: socket.socket,
    plaintext_reservation: socket.socket,
    shutdown: Shutdown,
) -> dict[str, str]:
    slapd, schemas = ldap_paths()
    module = slapd_mdb(slapd)
    directory = root / "ldap"
    directory.mkdir(mode=0o700)
    data = directory / "data"
    data.mkdir(mode=0o700)
    make_certificates(directory)
    shutdown.check()
    ca = directory / "ca.pem"
    config = directory / "slapd.conf"
    include = "".join(f"include {ldap_quote(schemas / name)}\n" for name in SCHEMAS)
    config.write_text(
        include
        + module
        + f"""
TLSCACertificateFile {ldap_quote(ca)}
TLSCertificateFile {ldap_quote(directory / "server.pem")}
TLSCertificateKeyFile {ldap_quote(directory / "server.key")}
TLSVerifyClient never
pidfile {ldap_quote(directory / "slapd.pid")}
argsfile {ldap_quote(directory / "slapd.args")}

database mdb
maxsize 16777216
suffix "{SUFFIX}"
directory {ldap_quote(data)}
access to attrs=userPassword by anonymous auth by * none
access to dn.subtree="{BASE_DN}" by dn.exact="{BIND_DN}" read by * none
access to * by * none
""",
        encoding="utf-8",
    )
    bind_password, owner_password, approver_password = (secrets.token_hex(24) for _ in range(3))
    accounts = (("owner", owner_password), ("approver", approver_password))
    users = "".join(
        f"\ndn: uid={name},{BASE_DN}\nobjectClass: inetOrgPerson\nuid: {name}\ncn: {name}\n"
        f"sn: {name}\nuserPassword: {password_hash(password)}\n"
        for name, password in accounts
    )
    checked(
        [slapd, "-T", "add", "-f", config],
        cwd=directory,
        text=f"""dn: {SUFFIX}
objectClass: dcObject
objectClass: organization
dc: gateway
o: Gateway Test

dn: {BASE_DN}
objectClass: organizationalUnit
ou: people

dn: {BIND_DN}
objectClass: organizationalRole
objectClass: simpleSecurityObject
cn: lookup
userPassword: {password_hash(bind_password)}
"""
        + users,
        quiet_error=True,
    )
    port = reservation.getsockname()[1]
    plaintext_uri = f"ldap://{HOST}:{plaintext_reservation.getsockname()[1]}"
    listen_uris = f"ldaps://{HOST}:{port} {plaintext_uri}"
    # ldap3's hostname check on Python 3.12 accepts DNS SANs, not IP SANs.
    client_uri = f"ldaps://localhost:{port}"
    shutdown.check()
    log = directory / "slapd.log"
    reservation.close()
    plaintext_reservation.close()
    process = start_server([slapd, "-d", "0", "-f", config, "-h", listen_uris], log)
    stack.callback(stop_process, process)
    tls = ssl.create_default_context(cafile=str(ca))
    deadline = time.monotonic() + 15
    while True:
        check_startup(process, log, deadline, shutdown)
        try:
            with (
                socket.create_connection((HOST, port), timeout=1) as conn,
                tls.wrap_socket(conn, server_hostname="localhost"),
            ):
                break
        except (ConnectionError, TimeoutError):
            time.sleep(0.1)

    variables = {
        "URI": client_uri,
        "PLAINTEXT_URI": plaintext_uri,
        "CA_FILE": str(ca),
        "BASE_DN": BASE_DN,
        "BIND_DN": BIND_DN,
        "BIND_PASSWORD": bind_password,
        "OWNER_USERNAME": "owner",
        "OWNER_PASSWORD": owner_password,
        "APPROVER_USERNAME": "approver",
        "APPROVER_PASSWORD": approver_password,
    }
    return {f"GATEWAY_TEST_LDAP_{key}": value for key, value in variables.items()}


def run_command(command: list[str], env: dict[str, str], shutdown: Shutdown) -> int:
    shutdown.check()
    child = subprocess.Popen(command, env=env, start_new_session=True)
    try:
        while True:
            shutdown.check()
            try:
                code = child.wait(timeout=0.1)
                return code if code >= 0 else 128 - code
            except subprocess.TimeoutExpired:
                pass
    finally:
        stop_process(child, shutdown.signum or signal.SIGTERM)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, usage="%(prog)s <command> [args ...]")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    command = parser.parse_args().command
    if command[:1] == ["--"]:
        command = command[1:]
    if not command:
        parser.error("a child command is required")
    if os.geteuid() == 0:
        parser.error("run as a non-root user (required by initdb)")

    shutdown = Shutdown()
    try:
        with ExitStack() as stack:
            for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
                stack.callback(signal.signal, signum, signal.signal(signum, shutdown.request))
            root = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="gateway-tests-")))
            pg_port = stack.enter_context(closing(reserve_port()))
            ldap_port = stack.enter_context(closing(reserve_port()))
            ldap_plaintext_port = stack.enter_context(closing(reserve_port()))
            env = dict(os.environ)
            env.update(start_postgres(stack, root, pg_port, shutdown))
            env.update(start_ldap(stack, root, ldap_port, ldap_plaintext_port, shutdown))
            code = run_command(command, env, shutdown)
            shutdown.check()
        shutdown.check()
        return code
    except Interrupted as exc:
        return 128 + int(exc.args[0])
    except (FixtureError, OSError, subprocess.TimeoutExpired) as exc:
        if shutdown.signum is not None:
            return 128 + shutdown.signum
        print(f"test-services: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
