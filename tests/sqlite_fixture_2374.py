"""Test-only SQLite connections: commit/rollback and close on scope exit."""
import sqlite3


class ClosingConnection(sqlite3.Connection):
    def __exit__(self, *exc):
        try:
            return super().__exit__(*exc)
        finally:
            self.close()


def connect(*args, **kwargs):
    return sqlite3.connect(*args, factory=ClosingConnection, **kwargs)
