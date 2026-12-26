-- Boards being built, waiting for the person. See docs/BOARDS.md. The work itself is in LangGraph's
-- checkpoint tables under thread_id = id; db.py deletes the two together.

CREATE TABLE drafts (
    id         text PRIMARY KEY,
    token_hash text NOT NULL,              -- SHA-256 of the token, never the token
    board_id   text,                       -- the board being edited; null: a new one
    busy_until timestamptz,                -- set while one server is working on it
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX drafts_created_at ON drafts (created_at);
