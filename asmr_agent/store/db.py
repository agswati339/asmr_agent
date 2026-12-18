"""SQLite connection and schema. One file for all runs: data/asmr_agent.db."""

import sqlite3
from pathlib import Path

from . import paths
from .states import ALL_STATES

_STATE_LIST = ", ".join(f"'{s}'" for s in ALL_STATES)

SCHEMA_V1 = f"""
CREATE TABLE runs (
    id          INTEGER PRIMARY KEY,
    run_date    TEXT NOT NULL UNIQUE,          -- YYYY-MM-DD, IST
    template    TEXT,
    status      TEXT NOT NULL DEFAULT 'running'
                CHECK (status IN ('running', 'done', 'failed')),
    error       TEXT,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE videos (
    id               INTEGER PRIMARY KEY,
    run_id           INTEGER NOT NULL REFERENCES runs(id),
    parent_video_id  INTEGER REFERENCES videos(id),
    version          INTEGER NOT NULL,
    template         TEXT NOT NULL,
    state            TEXT NOT NULL CHECK (state IN ({_STATE_LIST})),
    seed             INTEGER,
    params_json      TEXT,
    duration_s       REAL,
    width            INTEGER,
    height           INTEGER,
    fps              REAL,
    edit_notes       TEXT,
    emailed_at       TEXT,
    expires_at       TEXT,
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL,
    UNIQUE (run_id, version)
);

CREATE TABLE briefs (
    video_id    INTEGER PRIMARY KEY REFERENCES videos(id),
    brief_json  TEXT NOT NULL,
    title       TEXT,
    caption     TEXT,
    hashtags    TEXT,
    model       TEXT,
    created_at  TEXT NOT NULL
);

CREATE TABLE generation_attempts (
    id          INTEGER PRIMARY KEY,
    video_id    INTEGER NOT NULL REFERENCES videos(id),
    attempt_no  INTEGER NOT NULL,
    seed        INTEGER NOT NULL,
    result      TEXT NOT NULL CHECK (result IN ('ok', 'failed_format',
                'failed_photosensitivity', 'failed_uniqueness', 'error')),
    detail      TEXT,
    created_at  TEXT NOT NULL,
    UNIQUE (video_id, attempt_no)
);

CREATE TABLE fingerprints (
    video_id     INTEGER NOT NULL REFERENCES videos(id),
    frame_index  INTEGER NOT NULL,
    phash        TEXT NOT NULL,
    PRIMARY KEY (video_id, frame_index)
);

CREATE TABLE approval_tokens (
    token_hash  TEXT PRIMARY KEY,              -- sha256 of the raw token
    video_id    INTEGER NOT NULL REFERENCES videos(id),
    action      TEXT NOT NULL CHECK (action IN ('approve', 'edit', 'reject')),
    expires_at  TEXT NOT NULL,
    used_at     TEXT
);

CREATE TABLE uploads (
    id            INTEGER PRIMARY KEY,
    video_id      INTEGER NOT NULL REFERENCES videos(id),
    platform      TEXT NOT NULL CHECK (platform IN ('youtube', 'x')),
    status        TEXT NOT NULL CHECK (status IN ('pending', 'uploaded', 'failed')),
    external_id   TEXT,
    url           TEXT,
    error         TEXT,
    attempted_at  TEXT NOT NULL,
    UNIQUE (video_id, platform)
);

CREATE TABLE state_events (
    id          INTEGER PRIMARY KEY,
    video_id    INTEGER NOT NULL REFERENCES videos(id),
    from_state  TEXT,
    to_state    TEXT NOT NULL,
    reason      TEXT,
    at          TEXT NOT NULL
);

CREATE TABLE assets (
    id        INTEGER PRIMARY KEY,
    kind      TEXT NOT NULL CHECK (kind IN ('sound', 'font', 'visual', 'music')),
    name      TEXT NOT NULL,
    source    TEXT NOT NULL,
    licence   TEXT NOT NULL,
    sha256    TEXT NOT NULL UNIQUE,
    added_at  TEXT NOT NULL
);

CREATE TABLE video_assets (
    video_id  INTEGER NOT NULL REFERENCES videos(id),
    asset_id  INTEGER NOT NULL REFERENCES assets(id),
    PRIMARY KEY (video_id, asset_id)
);
"""

MIGRATIONS = [SCHEMA_V1]


def connect(path: Path | str = None) -> sqlite3.Connection:
    """Open the database, creating and migrating it if needed."""
    path = Path(path) if path is not None else paths.DB_PATH
    if str(path) != ":memory:":
        path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA busy_timeout = 30000")
    migrate(conn)
    return conn


def migrate(conn: sqlite3.Connection) -> None:
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    for i, script in enumerate(MIGRATIONS[version:], start=version + 1):
        conn.executescript(f"BEGIN;\n{script}\nPRAGMA user_version = {i};\nCOMMIT;")


def backup(conn: sqlite3.Connection, dest: Path | str) -> None:
    """Write a single self-contained copy of the database to dest."""
    out = sqlite3.connect(dest)
    try:
        conn.backup(out)
    finally:
        out.close()
