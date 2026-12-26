"""A real PostgreSQL for the tests: one server for the session, a clean schema for each test.

FIRELENS_TEST_DATABASE_URL is used when set (CI). Otherwise a throwaway server is started from
the installed binaries and removed when the tests end. With neither, the tests fail: they are
never skipped, or the shared state would go unchecked without anyone noticing.
"""

from __future__ import annotations

import asyncio
import atexit
import functools
import os
import secrets
import shutil
import socket
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest
from firelens import db
from psycopg import sql
from psycopg.conninfo import make_conninfo

HELP = "No PostgreSQL found. Install it, or set FIRELENS_TEST_DATABASE_URL."


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _binaries() -> Path:
    installed = sorted(Path("/usr/lib/postgresql").glob("*/bin"), key=lambda p: float(p.parent.name))
    if installed:
        return installed[-1]
    if found := shutil.which("pg_ctl"):
        return Path(found).parent
    pytest.fail(HELP)


@functools.cache
def server() -> str:
    if url := os.environ.get("FIRELENS_TEST_DATABASE_URL"):
        return url
    binaries = _binaries()
    root = os.geteuid() == 0  # Postgres refuses to run as root
    home = Path(tempfile.mkdtemp(prefix="firelens-pg-", dir="/tmp" if root else None))
    atexit.register(shutil.rmtree, home, ignore_errors=True)
    identity: dict[str, Any] = {}
    if root:
        shutil.chown(home, "postgres", "postgres")
        identity = {"user": "postgres", "group": "postgres", "extra_groups": []}

    def run(program: str, *args: str) -> None:
        done = subprocess.run(
            [binaries / program, *args], cwd=home, capture_output=True, text=True, timeout=60, **identity
        )
        if done.returncode:
            pytest.fail(f"{program} failed: {done.stderr or done.stdout}")

    port = free_port()
    run("initdb", "-D", "data", "-U", "postgres", "-A", "trust", "-E", "UTF8", "--no-sync")
    options = f"-p {port} -c listen_addresses=127.0.0.1 -c unix_socket_directories='' -F"
    run("pg_ctl", "-D", "data", "-l", "log", "-o", options, "-w", "start")
    atexit.register(run, "pg_ctl", "-D", "data", "-m", "immediate", "-w", "stop")  # runs first
    return f"postgresql://postgres@127.0.0.1:{port}/postgres"


def query(url: str, statement: str, *values: Any) -> list[tuple[Any, ...]]:
    """Look at, or arrange, what is in the database."""
    with psycopg.connect(url, autocommit=True) as connection:
        cursor = connection.execute(statement.encode(), values or None)
        return cursor.fetchall() if cursor.description else []


def unreachable() -> str:
    return f"postgresql://firelens:s3cret@127.0.0.1:{free_port()}/nothing"


@pytest.fixture
def empty_database() -> Iterator[str]:
    """A connection string whose tables land in a schema of their own, not yet migrated."""
    url, name = server(), f"test_{secrets.token_hex(6)}"
    with psycopg.connect(url, autocommit=True) as connection:
        connection.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(name)))
    yield make_conninfo(url, options=f"-c search_path={name}")
    with psycopg.connect(url, autocommit=True) as connection:
        connection.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(name)))


@pytest.fixture
def database(empty_database: str) -> str:
    asyncio.run(db.migrate(empty_database))
    return empty_database
