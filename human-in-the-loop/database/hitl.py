import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


DIRECTORY = Path(__file__).parent
HITL_PATH = DIRECTORY / "hitl.db"


def utc_now() -> str:
    # One fixed format, so ISO strings compare correctly in SQL.
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class HitlDatabase:
    """Connection and schema for hitl.db.

    The agent never gets this database; generated SQL runs only against shop.db.
    """

    def __init__(self, path: Path = HITL_PATH) -> None:
        self.path = path

    def create(self) -> None:
        if self.path.exists():
            return
        schema = (DIRECTORY / "hitl_schema.sql").read_text(encoding="utf-8")
        with self.connect() as connection:
            # WAL lets the approver read while the worker writes. The setting is
            # stored in the file, so it is enough to set it once.
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(schema)

    @contextmanager
    def connect(self) -> Generator[sqlite3.Connection]:
        """Short-lived connection: commits on success, rolls back on error, always closes."""
        # timeout: wait for the other process instead of failing with "database is locked".
        connection = sqlite3.connect(self.path, timeout=5)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            with connection:
                yield connection
        finally:
            connection.close()
