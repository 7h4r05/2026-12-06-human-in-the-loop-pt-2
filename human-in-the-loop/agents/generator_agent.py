import json
from datetime import date
from core.logger import log
from core.ollama_client import OllamaClient
from database.conversations import ConversationRepository


# Messages kept after the original question. Each revision adds two
# (reviewer feedback and the new SQL), so 12 keeps the last six of them.
HISTORY_LIMIT = 12

SCHEMA = {
    "type": "object",
    "properties": {
        "sql": {"type": "string"}
    },
    "required": ["sql"],
}

SYSTEM_PROMPT = (
    "You translate requests from a non-technical user into SQLite statements.\n\n"
    "Rules:\n"
    "- Write a single statement that fulfils the request. It can read or change data.\n"
    "- Use only tables and columns from the provided schema.\n"
    "- Dates are ISO text, YYYY-MM-DD. Work out relative dates from the provided date.\n"
    "- For SELECT: list explicit columns, never use SELECT *.\n"
    "- For SELECT: use LIMIT 100 unless the query returns one aggregate row.\n"
    "- Never use LIMIT in UPDATE or DELETE.\n"
    "- Return only SQL in the 'sql' field, without Markdown or explanation."
)


class GeneratorAgent:
    def __init__(self, client: OllamaClient, conversations: ConversationRepository) -> None:
        self.client = client
        self.conversations = conversations

    def prompt_init(self, question: str, db_schema: str) -> tuple[str, str]:
        """Starts a new conversation. Returns (conversation_id, sql)."""
        conversation_id = self.conversations.create(question)
        self.conversations.append_message(conversation_id, "user", f"Question: {question}")
        return conversation_id, self._generate(conversation_id, db_schema)

    def prompt_improve(
        self,
        conversation_id: str,
        comment: str | None,
        correction: str,
        db_schema: str,
    ) -> str:
        """Continues a conversation after the reviewer rejected the query."""
        self.conversations.append_message(
            conversation_id,
            "user",
            f"The reviewer rejected the query. Comment: {comment or 'none'}\n"
            f"Correction: {correction or 'keep the original request and apply the reviewer comment'}",
        )
        return self._generate(conversation_id, db_schema)

    def _generate(self, conversation_id: str, db_schema: str) -> str:
        # Only the dialogue is stored. The system prompt, date and schema are
        # rebuilt on every call, so a resumed conversation gets current ones.
        question, *rounds = self.conversations.load_messages(conversation_id)
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"Today is {date.today().isoformat()}.\nSchema: {db_schema}"},
            # The original question always stays; only the oldest rounds are trimmed.
            question,
            *rounds[-HISTORY_LIMIT:],
        ]
        log("GeneratorAgent._generate: messages", messages)
        content = self.client.chat(messages=messages, schema=SCHEMA)
        sql = json.loads(content)["sql"]
        log("GeneratorAgent._generate: sql", sql)
        self.conversations.append_message(conversation_id, "assistant", sql)
        return sql
