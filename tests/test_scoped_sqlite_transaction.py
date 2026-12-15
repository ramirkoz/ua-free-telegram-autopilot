"""SQLite transaction scope must release handles on Windows and POSIX."""
import sqlite3
import pytest
from telegram_autopilot.v2.storage import V2Store


def test_commit_and_close(tmp_path):
    path = tmp_path / "scope.db"
    store = V2Store(path)
    with store.transaction() as con:
        con.execute("CREATE TABLE scope_fixture (value TEXT)")
        con.execute("INSERT INTO scope_fixture VALUES ('ok')")
    with pytest.raises(sqlite3.ProgrammingError):
        con.execute("SELECT 1")
    with store.connect() as check:
        assert check.execute("SELECT value FROM scope_fixture").fetchone()[0] == "ok"
    path.unlink()


def test_rollback_and_close(tmp_path):
    store = V2Store(tmp_path / "scope.db")
    with store.transaction() as con:
        con.execute("CREATE TABLE rollback_fixture (value TEXT)")
    with pytest.raises(RuntimeError, match="rollback"):
        with store.transaction() as failed:
            failed.execute("INSERT INTO rollback_fixture VALUES ('bad')")
            raise RuntimeError("rollback")
    with pytest.raises(sqlite3.ProgrammingError):
        failed.execute("SELECT 1")
    with store.connect() as check:
        assert check.execute("SELECT COUNT(*) FROM rollback_fixture").fetchone()[0] == 0
