"""Typed access to the store. All writes go through here."""

import hashlib
import json
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from . import states

PLATFORMS = ("youtube", "x")
ACTIONS = ("approve", "edit", "reject")


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def tx(conn: sqlite3.Connection):
    """Write transaction; takes the write lock up front so races fail fast."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


class RunAlreadyExists(Exception):
    """generate runs at most once per date."""


# --- runs -----------------------------------------------------------------

def create_run(conn, run_date: str, template: str | None = None) -> int:
    t = now()
    try:
        with tx(conn):
            cur = conn.execute(
                "INSERT INTO runs (run_date, template, created_at, updated_at)"
                " VALUES (?, ?, ?, ?)", (run_date, template, t, t))
    except sqlite3.IntegrityError as e:
        raise RunAlreadyExists(run_date) from e
    return cur.lastrowid


def finish_run(conn, run_id: int, status: str, error: str | None = None) -> None:
    with tx(conn):
        conn.execute("UPDATE runs SET status = ?, error = ?, updated_at = ? WHERE id = ?",
                     (status, error, now(), run_id))


def set_run_template(conn, run_id: int, template: str) -> None:
    with tx(conn):
        conn.execute("UPDATE runs SET template = ?, updated_at = ? WHERE id = ?",
                     (template, now(), run_id))


def get_run(conn, run_id: int):
    return conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()


# --- videos and state -----------------------------------------------------

def create_video(conn, run_id: int, template: str,
                 parent_video_id: int | None = None,
                 edit_notes: str | None = None) -> int:
    """New video in state `generating`. Version is 1, or parent's version + 1."""
    t = now()
    with tx(conn):
        version = 1
        if parent_video_id is not None:
            version = conn.execute("SELECT version FROM videos WHERE id = ?",
                                   (parent_video_id,)).fetchone()[0] + 1
        cur = conn.execute(
            "INSERT INTO videos (run_id, parent_video_id, version, template, state,"
            " edit_notes, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (run_id, parent_video_id, version, template, states.GENERATING,
             edit_notes, t, t))
        vid = cur.lastrowid
        conn.execute("INSERT INTO state_events (video_id, from_state, to_state, at)"
                     " VALUES (?, NULL, ?, ?)", (vid, states.GENERATING, t))
    return vid


def get_video(conn, video_id: int):
    return conn.execute("SELECT * FROM videos WHERE id = ?", (video_id,)).fetchone()


def transition(conn, video_id: int, to_state: str, reason: str | None = None,
               **fields) -> None:
    """Change state, log the event, and optionally set other video columns, atomically."""
    allowed = {"seed", "params_json", "duration_s", "width", "height", "fps",
               "emailed_at", "expires_at"}
    bad = set(fields) - allowed
    if bad:
        raise ValueError(f"cannot set {bad} via transition")
    t = now()
    with tx(conn):
        row = conn.execute("SELECT state FROM videos WHERE id = ?", (video_id,)).fetchone()
        if row is None:
            raise KeyError(video_id)
        from_state = row[0]
        states.check(from_state, to_state)
        sets = ", ".join(f"{k} = ?" for k in fields)
        sets = f"state = ?, updated_at = ?{', ' + sets if sets else ''}"
        cur = conn.execute(f"UPDATE videos SET {sets} WHERE id = ? AND state = ?",
                           (to_state, t, *fields.values(), video_id, from_state))
        if cur.rowcount != 1:
            raise states.StateConflict(video_id)
        conn.execute("INSERT INTO state_events (video_id, from_state, to_state, reason, at)"
                     " VALUES (?, ?, ?, ?, ?)", (video_id, from_state, to_state, reason, t))


def videos_in_state(conn, state: str):
    return conn.execute("SELECT * FROM videos WHERE state = ? ORDER BY id", (state,)).fetchall()


def due_for_expiry(conn, at: str | None = None):
    return conn.execute(
        "SELECT * FROM videos WHERE state = ? AND expires_at <= ? ORDER BY id",
        (states.AWAITING_APPROVAL, at or now())).fetchall()


def history_for_template(conn, template: str, exclude_video_id: int | None = None):
    """Past videos of a template that passed validation, for uniqueness checks."""
    return conn.execute(
        "SELECT v.*, b.brief_json FROM videos v LEFT JOIN briefs b ON b.video_id = v.id"
        " WHERE v.template = ? AND v.state NOT IN (?, ?) AND v.id IS NOT ?"
        " ORDER BY v.id",
        (template, states.GENERATING, states.FAILED_GENERATE, exclude_video_id)).fetchall()


def last_used_by_template(conn) -> dict[str, str]:
    """template -> most recent run_date, for least-recently-used selection."""
    rows = conn.execute("SELECT template, MAX(run_date) FROM runs"
                        " WHERE template IS NOT NULL GROUP BY template").fetchall()
    return {r[0]: r[1] for r in rows}


# --- briefs, attempts, fingerprints ---------------------------------------

def save_brief(conn, video_id: int, brief: dict, model: str | None = None) -> None:
    hashtags = brief.get("hashtags")
    if isinstance(hashtags, list):
        hashtags = " ".join(hashtags)
    with tx(conn):
        conn.execute(
            "INSERT OR REPLACE INTO briefs (video_id, brief_json, title, caption,"
            " hashtags, model, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (video_id, json.dumps(brief), brief.get("title"), brief.get("caption"),
             hashtags, model, now()))


def get_brief(conn, video_id: int):
    return conn.execute("SELECT * FROM briefs WHERE video_id = ?", (video_id,)).fetchone()


def record_attempt(conn, video_id: int, seed: int, result: str,
                   detail: str | None = None) -> int:
    with tx(conn):
        n = conn.execute("SELECT COUNT(*) FROM generation_attempts WHERE video_id = ?",
                         (video_id,)).fetchone()[0] + 1
        conn.execute(
            "INSERT INTO generation_attempts (video_id, attempt_no, seed, result, detail,"
            " created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (video_id, n, seed, result, detail, now()))
    return n


def attempts(conn, video_id: int):
    return conn.execute("SELECT * FROM generation_attempts WHERE video_id = ?"
                        " ORDER BY attempt_no", (video_id,)).fetchall()


def save_fingerprints(conn, video_id: int, phashes: list[str]) -> None:
    with tx(conn):
        conn.execute("DELETE FROM fingerprints WHERE video_id = ?", (video_id,))
        conn.executemany("INSERT INTO fingerprints (video_id, frame_index, phash)"
                         " VALUES (?, ?, ?)",
                         [(video_id, i, h) for i, h in enumerate(phashes)])


def fingerprints(conn, video_id: int) -> list[str]:
    return [r[0] for r in conn.execute(
        "SELECT phash FROM fingerprints WHERE video_id = ? ORDER BY frame_index",
        (video_id,))]


# --- approval tokens ------------------------------------------------------

def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def create_tokens(conn, video_id: int, expires_at: str) -> dict[str, str]:
    """Return {action: raw_token}. Only hashes are stored."""
    raw = {a: secrets.token_urlsafe(32) for a in ACTIONS}
    with tx(conn):
        conn.executemany(
            "INSERT INTO approval_tokens (token_hash, video_id, action, expires_at)"
            " VALUES (?, ?, ?, ?)",
            [(_hash(t), video_id, a, expires_at) for a, t in raw.items()])
    return raw


def consume_token(conn, raw_token: str, at: str | None = None):
    """Use a token once. Returns (video_id, action), or None if unknown, used or expired.
    Using any one of a video's tokens marks all of its tokens used."""
    at = at or now()
    with tx(conn):
        row = conn.execute(
            "SELECT video_id, action FROM approval_tokens WHERE token_hash = ?"
            " AND used_at IS NULL AND expires_at > ?", (_hash(raw_token), at)).fetchone()
        if row is None:
            return None
        conn.execute("UPDATE approval_tokens SET used_at = ? WHERE video_id = ?"
                     " AND used_at IS NULL", (at, row[0]))
    return row[0], row[1]


# --- uploads --------------------------------------------------------------

def record_upload(conn, video_id: int, platform: str, status: str,
                  external_id: str | None = None, url: str | None = None,
                  error: str | None = None) -> None:
    with tx(conn):
        conn.execute(
            "INSERT INTO uploads (video_id, platform, status, external_id, url, error,"
            " attempted_at) VALUES (?, ?, ?, ?, ?, ?, ?)"
            " ON CONFLICT (video_id, platform) DO UPDATE SET status = excluded.status,"
            " external_id = excluded.external_id, url = excluded.url,"
            " error = excluded.error, attempted_at = excluded.attempted_at",
            (video_id, platform, status, external_id, url, error, now()))


def platforms_pending(conn, video_id: int) -> list[str]:
    """Platforms not yet successfully uploaded; retry only these."""
    done = {r[0] for r in conn.execute(
        "SELECT platform FROM uploads WHERE video_id = ? AND status = 'uploaded'",
        (video_id,))}
    return [p for p in PLATFORMS if p not in done]


# --- rights ledger --------------------------------------------------------

def add_asset(conn, kind: str, name: str, source: str, licence: str, sha256: str) -> int:
    with tx(conn):
        conn.execute(
            "INSERT OR IGNORE INTO assets (kind, name, source, licence, sha256, added_at)"
            " VALUES (?, ?, ?, ?, ?, ?)", (kind, name, source, licence, sha256, now()))
        return conn.execute("SELECT id FROM assets WHERE sha256 = ?", (sha256,)).fetchone()[0]


def link_asset(conn, video_id: int, asset_id: int) -> None:
    with tx(conn):
        conn.execute("INSERT OR IGNORE INTO video_assets (video_id, asset_id) VALUES (?, ?)",
                     (video_id, asset_id))


# --- metrics --------------------------------------------------------------

METRICS = {  # report label -> state whose entry counts it
    "generated": states.VALIDATED,
    "approved": states.APPROVED,
    "edit_requested": states.EDIT_REQUESTED,
    "rejected": states.REJECTED,
    "expired": states.EXPIRED,
    "uploaded": states.UPLOADED,
    "failed_upload": states.FAILED_UPLOAD,
    "failed_generate": states.FAILED_GENERATE,
}


def metrics(conn) -> dict[str, int]:
    """Counted from the state-events log (design.md, Metrics, 2026-12-18)."""
    counts = dict(conn.execute(
        "SELECT to_state, COUNT(DISTINCT video_id) FROM state_events GROUP BY to_state"))
    return {label: counts.get(state, 0) for label, state in METRICS.items()}
