-- One user request, possibly regenerated several times after reviewer feedback.
CREATE TABLE conversations (
    id TEXT PRIMARY KEY,              -- uuid4
    question TEXT NOT NULL,
    created_at TEXT NOT NULL
);

-- Append-only LLM context, replayed when the agent regenerates SQL.
CREATE TABLE messages (
    id INTEGER PRIMARY KEY,
    conversation_id TEXT NOT NULL REFERENCES conversations(id),
    seq INTEGER NOT NULL,             -- order within the conversation
    role TEXT NOT NULL CHECK (role IN ('system', 'user', 'assistant')),
    content TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (conversation_id, seq)
);

-- One concrete SQL statement waiting for a human decision.
CREATE TABLE approval_requests (
    id TEXT PRIMARY KEY,              -- uuid4, sent in queue messages
    conversation_id TEXT NOT NULL REFERENCES conversations(id),
    sql TEXT NOT NULL,
    sql_hash TEXT NOT NULL,           -- sha256 of sql; checked again before execution
    risk TEXT NOT NULL,
    estimated_rows INTEGER,           -- blast radius, NULL if unknown
    status TEXT NOT NULL CHECK (status IN (
        'pending', 'approved', 'rejected', 'expired',
        'executing', 'executed', 'failed', 'superseded', 'discarded'
    )),
    reviewer_comment TEXT,
    result TEXT,                      -- rows affected or error message
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    decided_at TEXT
);

CREATE INDEX idx_approval_requests_status ON approval_requests(status);
CREATE INDEX idx_messages_conversation ON messages(conversation_id, seq);
