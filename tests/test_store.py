import pytest

from asmr_agent import store
from asmr_agent.store import states as S


@pytest.fixture
def conn(tmp_path):
    return store.connect(tmp_path / "t.db")


def test_schema_and_migration_idempotent(tmp_path):
    p = tmp_path / "t.db"
    store.connect(p).close()
    c = store.connect(p)
    assert c.execute("PRAGMA user_version").fetchone()[0] == 1


def test_one_run_per_date(conn):
    store.create_run(conn, "2026-12-18")
    with pytest.raises(store.RunAlreadyExists):
        store.create_run(conn, "2026-12-18")


def test_happy_path_and_metrics(conn):
    r = store.create_run(conn, "2026-12-18", "bouncing_balls")
    v = store.create_video(conn, r, "bouncing_balls")
    store.record_attempt(conn, v, 1, "failed_photosensitivity", "flash")
    store.record_attempt(conn, v, 2, "ok")
    store.transition(conn, v, S.VALIDATED, seed=2, params_json="{}")
    store.transition(conn, v, S.AWAITING_APPROVAL, emailed_at="x", expires_at="y")
    store.transition(conn, v, S.APPROVED)
    store.transition(conn, v, S.UPLOADING)
    store.transition(conn, v, S.UPLOADED)
    assert store.get_video(conn, v)["seed"] == 2
    assert [a["attempt_no"] for a in store.attempts(conn, v)] == [1, 2]
    m = store.metrics(conn)
    assert m["generated"] == m["approved"] == m["uploaded"] == 1
    assert m["failed_generate"] == 0


def test_invalid_transition(conn):
    v = store.create_video(conn, store.create_run(conn, "2026-12-18"), "t")
    with pytest.raises(store.InvalidTransition):
        store.transition(conn, v, S.APPROVED)
    with pytest.raises(ValueError):
        store.transition(conn, v, S.VALIDATED, state="uploaded")


def test_edit_creates_new_version(conn):
    r = store.create_run(conn, "2026-12-18")
    v1 = store.create_video(conn, r, "t")
    v2 = store.create_video(conn, r, "t", parent_video_id=v1, edit_notes="slower")
    row = store.get_video(conn, v2)
    assert row["version"] == 2 and row["parent_video_id"] == v1


def test_tokens_single_use_and_shared(conn):
    v = store.create_video(conn, store.create_run(conn, "2026-12-18"), "t")
    toks = store.create_tokens(conn, v, "2999-01-01T00:00:00+00:00")
    assert store.consume_token(conn, toks["edit"]) == (v, "edit")
    assert store.consume_token(conn, toks["edit"]) is None
    assert store.consume_token(conn, toks["approve"]) is None
    raw = conn.execute("SELECT token_hash FROM approval_tokens").fetchall()
    assert all(r[0] not in toks.values() for r in raw)


def test_expired_token_rejected(conn):
    v = store.create_video(conn, store.create_run(conn, "2026-12-18"), "t")
    toks = store.create_tokens(conn, v, "2000-01-01T00:00:00+00:00")
    assert store.consume_token(conn, toks["approve"]) is None


def test_due_for_expiry(conn):
    v = store.create_video(conn, store.create_run(conn, "2026-12-18"), "t")
    store.transition(conn, v, S.VALIDATED)
    store.transition(conn, v, S.AWAITING_APPROVAL, expires_at="2026-12-19T00:00:00+00:00")
    assert store.due_for_expiry(conn, "2026-12-18T23:00:00+00:00") == []
    assert [r["id"] for r in store.due_for_expiry(conn, "2026-12-19T01:00:00+00:00")] == [v]


def test_upload_retry_only_failed_platform(conn):
    v = store.create_video(conn, store.create_run(conn, "2026-12-18"), "t")
    store.record_upload(conn, v, "youtube", "uploaded", external_id="abc")
    store.record_upload(conn, v, "x", "failed", error="503")
    assert store.platforms_pending(conn, v) == ["x"]
    store.record_upload(conn, v, "x", "uploaded")
    assert store.platforms_pending(conn, v) == []


def test_upload_failure_retry_transitions(conn):
    v = store.create_video(conn, store.create_run(conn, "2026-12-18"), "t")
    for s in (S.VALIDATED, S.AWAITING_APPROVAL, S.APPROVED, S.UPLOADING,
              S.FAILED_UPLOAD, S.UPLOADING, S.UPLOADED):
        store.transition(conn, v, s)
    m = store.metrics(conn)
    assert m["failed_upload"] == 1 and m["uploaded"] == 1


def test_history_and_lru(conn):
    r1 = store.create_run(conn, "2026-12-17", "a")
    store.create_run(conn, "2026-12-18", "b")
    good = store.create_video(conn, r1, "a")
    store.transition(conn, good, S.VALIDATED)
    store.save_brief(conn, good, {"title": "T", "hashtags": ["#a", "#b"]})
    bad = store.create_video(conn, r1, "a", parent_video_id=good)
    store.transition(conn, bad, S.FAILED_GENERATE)
    assert [h["id"] for h in store.history_for_template(conn, "a")] == [good]
    assert store.get_brief(conn, good)["hashtags"] == "#a #b"
    assert store.last_used_by_template(conn) == {"a": "2026-12-17", "b": "2026-12-18"}


def test_fingerprints_and_assets(conn):
    v = store.create_video(conn, store.create_run(conn, "2026-12-18"), "t")
    store.save_fingerprints(conn, v, ["ff00", "00ff"])
    assert store.fingerprints(conn, v) == ["ff00", "00ff"]
    a1 = store.add_asset(conn, "sound", "clink", "generated", "generated", "h1")
    assert store.add_asset(conn, "sound", "clink", "generated", "generated", "h1") == a1
    store.link_asset(conn, v, a1)


def test_backup_single_file(conn, tmp_path):
    store.create_run(conn, "2026-12-18")
    out = tmp_path / "copy.db"
    store.backup(conn, out)
    c2 = store.connect(out)
    assert c2.execute("SELECT COUNT(*) FROM runs").fetchone()[0] == 1
