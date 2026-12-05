import uuid

from database.hitl import HitlDatabase, utc_now


class ConversationRepository:
    def __init__(self, database: HitlDatabase) -> None:
        self.database = database

    def create(self, question: str) -> str:
        conversation_id = str(uuid.uuid4())
        with self.database.connect() as connection:
            connection.execute(
                "INSERT INTO conversations (id, question, created_at) VALUES (?, ?, ?)",
                (conversation_id, question, utc_now()),
            )
        return conversation_id

    def append_message(self, conversation_id: str, role: str, content: str) -> int:
        # seq is computed and inserted in one statement, so it is atomic.
        with self.database.connect() as connection:
            row = connection.execute(
                """
                INSERT INTO messages (conversation_id, seq, role, content, created_at)
                SELECT ?, COALESCE(MAX(seq), 0) + 1, ?, ?, ?
                FROM messages WHERE conversation_id = ?
                RETURNING seq
                """,
                (conversation_id, role, content, utc_now(), conversation_id),
            ).fetchone()
        return row["seq"]

    def load_messages(self, conversation_id: str, last: int | None = None) -> list[dict]:
        """Messages in chat format, oldest first. `last` keeps only the newest N."""
        with self.database.connect() as connection:
            rows = connection.execute(
                """
                SELECT role, content FROM (
                    SELECT seq, role, content FROM messages
                    WHERE conversation_id = ?
                    ORDER BY seq DESC
                    LIMIT ?
                ) ORDER BY seq
                """,
                (conversation_id, -1 if last is None else last),
            ).fetchall()
        return [{"role": row["role"], "content": row["content"]} for row in rows]
