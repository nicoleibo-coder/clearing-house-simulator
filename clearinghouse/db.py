"""Open the SQLite database and run transactions."""

import sqlite3
from contextlib import contextmanager
from pathlib import Path

SCHEMA = Path(__file__).with_name("schema.sql")


def connect(path: str) -> sqlite3.Connection:
    """Open the database, creating the tables if the file is new."""
    conn = sqlite3.connect(path, isolation_level=None)  # we BEGIN and COMMIT ourselves
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = FULL")
    if not conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'postings'").fetchone():
        # One transaction, so a crash here cannot leave half a schema behind.
        conn.executescript("BEGIN;\n" + SCHEMA.read_text() + "\nCOMMIT;")
    return conn


@contextmanager
def transaction(conn: sqlite3.Connection):
    """Everything inside happens, or none of it does."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")
