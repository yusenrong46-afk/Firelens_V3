-- Boards and their history, and the state several servers share. See docs/BOARDS.md.

CREATE TABLE boards (
    id         text PRIMARY KEY,
    edit_hash  text NOT NULL,              -- SHA-256 of the token, never the token
    view_hash  text,                       -- null: no view link
    version    integer NOT NULL,
    spec       jsonb NOT NULL,             -- a board.Board: no status, distance or fire name
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    opened_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX boards_opened_at ON boards (opened_at);

CREATE TABLE board_versions (
    board_id   text NOT NULL REFERENCES boards (id) ON DELETE CASCADE,
    version    integer NOT NULL,
    before     integer,                    -- the version undo returns to; null: nothing to undo
    spec       jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (board_id, version)
);

CREATE TABLE conversations (
    id_hash    text PRIMARY KEY,
    state      jsonb,                      -- null until the first turn is saved
    busy_until timestamptz,                -- set while one server is answering
    used_at    timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX conversations_used_at ON conversations (used_at);

CREATE TABLE spend (
    day date PRIMARY KEY,                  -- UTC
    usd double precision NOT NULL
);

CREATE TABLE rate_limits (
    key_hash     text NOT NULL,
    window_start timestamptz NOT NULL,
    hits         integer NOT NULL,
    PRIMARY KEY (key_hash, window_start)
);
