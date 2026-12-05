import hashlib
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import StrEnum

from database.hitl import HitlDatabase, utc_now


DEFAULT_TTL = timedelta(minutes=15)


class Status(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"
    EXECUTING = "executing"
    EXECUTED = "executed"
    FAILED = "failed"
    SUPERSEDED = "superseded"
    DISCARDED = "discarded"


def hash_sql(sql: str) -> str:
    return hashlib.sha256(sql.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class ApprovalRequest:
    id: str
    conversation_id: str
    sql: str
    sql_hash: str
    risk: str
    estimated_rows: int | None
    status: Status
    reviewer_comment: str | None
    result: str | None
    created_at: str
    expires_at: str
    decided_at: str | None

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "ApprovalRequest":
        data = dict(row)
        data["status"] = Status(data["status"])
        return cls(**data)

    def is_intact(self) -> bool:
        """True when the stored SQL is still the SQL the reviewer saw."""
        return hash_sql(self.sql) == self.sql_hash


class ApprovalRepository:
    def __init__(self, database: HitlDatabase) -> None:
        self.database = database

    def create(
        self,
        conversation_id: str,
        sql: str,
        risk: str,
        estimated_rows: int | None = None,
        ttl: timedelta = DEFAULT_TTL,
    ) -> ApprovalRequest:
        now = datetime.now(timezone.utc)
        with self.database.connect() as connection:
            row = connection.execute(
                """
                INSERT INTO approval_requests (
                    id, conversation_id, sql, sql_hash, risk, estimated_rows,
                    status, created_at, expires_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                RETURNING *
                """,
                (
                    str(uuid.uuid4()),
                    conversation_id,
                    sql,
                    hash_sql(sql),
                    risk,
                    estimated_rows,
                    Status.PENDING,
                    now.isoformat(timespec="seconds"),
                    (now + ttl).isoformat(timespec="seconds"),
                ),
            ).fetchone()
        return ApprovalRequest.from_row(row)

    def get(self, request_id: str) -> ApprovalRequest | None:
        with self.database.connect() as connection:
            row = connection.execute(
                "SELECT * FROM approval_requests WHERE id = ?", (request_id,)
            ).fetchone()
        return ApprovalRequest.from_row(row) if row else None

    def list_rejected(self) -> list[ApprovalRequest]:
        # No expires_at filter: the deadline is for the reviewer, not for the user.
        with self.database.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM approval_requests WHERE status = ? ORDER BY decided_at",
                (Status.REJECTED,),
            ).fetchall()
        return [ApprovalRequest.from_row(row) for row in rows]

    def list_pending(self) -> list[ApprovalRequest]:
        with self.database.connect() as connection:
            rows = connection.execute(
                """
                SELECT * FROM approval_requests
                WHERE status = ? AND expires_at > ?
                ORDER BY created_at
                """,
                (Status.PENDING, utc_now()),
            ).fetchall()
        return [ApprovalRequest.from_row(row) for row in rows]

    def decide(
        self,
        request_id: str,
        approved: bool,
        comment: str | None = None,
    ) -> ApprovalRequest | None:
        """pending -> approved/rejected. Fails closed for expired requests."""
        now = utc_now()
        return self._transition(
            request_id,
            Status.PENDING,
            Status.APPROVED if approved else Status.REJECTED,
            extra_sql="AND expires_at > ?",
            extra_params=(now,),
            reviewer_comment=comment,
            decided_at=now,
        )

    def discard(self, request_id: str) -> ApprovalRequest | None:
        """rejected -> discarded. The user gave up on a rejected request."""
        return self._transition(request_id, Status.REJECTED, Status.DISCARDED)

    def claim_for_execution(self, request_id: str) -> ApprovalRequest | None:
        """approved -> executing. Call before running the SQL, never after."""
        return self._transition(request_id, Status.APPROVED, Status.EXECUTING)

    def mark_executed(self, request_id: str, result: str) -> ApprovalRequest | None:
        return self._transition(request_id, Status.EXECUTING, Status.EXECUTED, result=result)

    def mark_failed(self, request_id: str, error: str) -> ApprovalRequest | None:
        return self._transition(request_id, Status.EXECUTING, Status.FAILED, result=error)

    def expire_pending(self) -> list[str]:
        """pending -> expired for every request past its deadline. Returns their ids."""
        now = utc_now()
        with self.database.connect() as connection:
            rows = connection.execute(
                """
                UPDATE approval_requests SET status = ?, decided_at = ?
                WHERE status = ? AND expires_at <= ?
                RETURNING id
                """,
                (Status.EXPIRED, now, Status.PENDING, now),
            ).fetchall()
        return [row["id"] for row in rows]

    def supersede(self, request_id: str) -> ApprovalRequest | None:
        """rejected -> superseded. Call before regenerating SQL for a rejected request."""
        return self._transition(request_id, Status.REJECTED, Status.SUPERSEDED)

    def _transition(
        self,
        request_id: str,
        expected: Status,
        new: Status,
        extra_sql: str = "",
        extra_params: tuple = (),
        **fields: object,
    ) -> ApprovalRequest | None:
        """Move one request from `expected` to `new` status.

        Returns None when the request is not in `expected` status anymore, for
        example when the same queue message is delivered twice. Only the caller
        that gets a request back may act on it.
        """
        UPDATABLE_COLUMNS = {"reviewer_comment", "decided_at", "result"}

        if not fields.keys() <= UPDATABLE_COLUMNS:
            raise ValueError(f"Cannot update columns: {set(fields) - UPDATABLE_COLUMNS}")
        assignments = ", ".join(["status = ?", *(f"{name} = ?" for name in fields)])
        with self.database.connect() as connection:
            row = connection.execute(
                f"""
                UPDATE approval_requests SET {assignments}
                WHERE id = ? AND status = ? {extra_sql}
                RETURNING *
                """,
                (new, *fields.values(), request_id, expected, *extra_params),
            ).fetchone()
        return ApprovalRequest.from_row(row) if row else None
