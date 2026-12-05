import sqlite3
from collections.abc import Generator
from contextlib import closing, contextmanager
from functools import cached_property
from pathlib import Path


DIRECTORY = Path(__file__).parent
SHOP_PATH = DIRECTORY / "shop.db"


class ShopDatabase:
    """Business data (customers, orders). The only database generated SQL runs against."""

    def __init__(self, path: Path = SHOP_PATH) -> None:
        self.path = path

    @cached_property
    def schema(self) -> str:
        """Schema shown to the agent. Contains only the business tables."""
        return (DIRECTORY / "shop_schema.sql").read_text(encoding="utf-8")

    def create(self) -> None:
        if self.path.exists():
            return
        seed = (DIRECTORY / "seed.sql").read_text(encoding="utf-8")
        with closing(sqlite3.connect(self.path)) as connection:
            # WAL lets one process read while another writes.
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(self.schema)
            connection.executescript(seed)

    @contextmanager
    def connect_read_only(self) -> Generator[sqlite3.Connection]:
        """Connection that cannot change data, for SAFE queries."""
        connection = sqlite3.connect(f"{self._uri()}?mode=ro", uri=True, timeout=5)
        try:
            yield connection
        finally:
            connection.close()

    @contextmanager
    def connect_read_write(self) -> Generator[sqlite3.Connection]:
        """Connection for approved writes: commits on success, rolls back on error."""
        # mode=rw does not create a missing database file.
        connection = sqlite3.connect(f"{self._uri()}?mode=rw", uri=True, timeout=5)
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def execute_read(self, query: str) -> list[tuple]:
        with self.connect_read_only() as connection:
            return connection.execute(query).fetchall()

    def validate(self, query: str) -> str | None:
        """Compiles the query without running it. Returns the error, or None if it is valid."""
        try:
            with self.connect_read_only() as connection:
                connection.execute(f"EXPLAIN {query}")
        except sqlite3.Error as exc:
            return str(exc)
        return None

    def execute_write(self, query: str) -> int:
        """Runs one approved statement in a transaction. Returns rows affected."""
        with self.connect_read_write() as connection:
            return connection.execute(query).rowcount

    def _uri(self) -> str:
        return self.path.resolve().as_uri()
