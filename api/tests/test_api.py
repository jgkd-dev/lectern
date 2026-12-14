from __future__ import annotations

import time
from pathlib import Path

from lectern.config import Settings
from lectern.main import create_app
from lectern.worker import Worker

from .conftest import put_chunk


def audio_path(client, sid: str, seq: int) -> Path | None:
    c = client.db.find_chunk(sid, seq)
    return Path(c["audio_path"]) if c and c["audio_path"] else None


def test_health(client):
    assert client.get("/api/health").json()["ok"] is True


def test_session_defaults(client, settings):
    s = client.post("/api/sessions", json={}).json()
    assert s["title"].startswith("Lecture ")
    assert s["keep_audio"] is settings.keep_audio_default is False
    assert [x["id"] for x in client.get("/api/sessions").json()] == [s["id"]]


def test_upload_is_idempotent(client, session):
    sid = session["id"]
    r1 = put_chunk(client, sid, 0, 0)
    assert r1.status_code == 201
    r2 = put_chunk(client, sid, 0, 0)
    assert r2.status_code == 200
    assert r1.json()["id"] == r2.json()["id"]
    assert len(client.db.list_chunks(sid)) == 1
    assert audio_path(client, sid, 0).exists()


def test_upload_rejects_bad_input(client, session, settings):
    sid = session["id"]
    assert put_chunk(client, "nope", 0, 0).status_code == 404
    assert put_chunk(client, sid, 0, 0, body=b"").status_code == 422
    assert client.put(f"/api/sessions/{sid}/chunks/0", content=b"x").status_code == 422  # no params
    big = b"RIFF\0\0\0\0WAVE" + b"\0" * settings.max_chunk_bytes
    assert put_chunk(client, sid, 1, 0, body=big).status_code == 413
    # nothing half-written is left behind
    folder = settings.audio_dir / sid
    assert not list(folder.glob("*.part")) and not list(folder.glob(".*"))


def test_transcribes_with_absolute_timestamps_and_deletes_audio(client, session):
    sid = session["id"]
    put_chunk(client, sid, 2, start_ms=30_000)
    path = audio_path(client, sid, 2)
    assert client.worker.process_one() is True
    segs = client.get(f"/api/sessions/{sid}/segments").json()
    assert [(s["start_ms"], s["end_ms"], s["text"]) for s in segs] == [
        (30_500, 32_000, "hello there"), (32_500, 34_000, "general kenobi")]
    assert not path.exists()
    assert audio_path(client, sid, 2) is None
    detail = client.get(f"/api/sessions/{sid}").json()
    assert detail["chunk_counts"]["done"] == 1
    assert detail["transcribed_until_ms"] == 45_000


def test_segment_times_are_clamped_to_the_chunk(client, session, fake):
    from lectern.transcriber import Segment
    fake.result = [Segment(14.0, 16.5, "runs past the end")]
    put_chunk(client, session["id"], 0, start_ms=0, duration_ms=15_000)
    client.worker.process_one()
    seg = client.get(f"/api/sessions/{session['id']}/segments").json()[0]
    assert (seg["start_ms"], seg["end_ms"]) == (14_000, 15_000)


def test_keep_audio_opt_in(client):
    sid = client.post("/api/sessions", json={"keep_audio": True}).json()["id"]
    put_chunk(client, sid, 0, 0)
    client.worker.process_one()
    assert audio_path(client, sid, 0).exists()
    assert client.get(f"/api/sessions/{sid}/chunks/0/audio").status_code == 200


def test_failed_audio_is_kept_and_can_be_retried(client, session, fake):
    sid = session["id"]
    fake.fail_times = 2  # max_attempts is 2
    put_chunk(client, sid, 0, 0)
    path = audio_path(client, sid, 0)

    client.worker.process_one()  # attempt 1: back in the queue
    assert client.db.find_chunk(sid, 0)["status"] == "queued"
    client.worker.process_one()  # attempt 2: failed for good
    chunk = client.db.find_chunk(sid, 0)
    assert chunk["status"] == "failed" and "decoder exploded" in chunk["error"]
    assert path.exists()
    assert client.worker.process_one() is False  # not retried on its own

    detail = client.get(f"/api/sessions/{sid}").json()
    assert detail["chunk_counts"]["failed"] == 1
    assert detail["failed"][0]["has_audio"] is True
    assert client.get(f"/api/sessions/{sid}/chunks/0/audio").status_code == 200

    assert client.post(f"/api/sessions/{sid}/retry").json() == {"requeued": 1}
    client.worker.process_one()
    assert client.db.find_chunk(sid, 0)["status"] == "done"
    assert not path.exists()


def test_failed_chunk_does_not_block_new_audio(client, session, fake):
    sid = session["id"]
    put_chunk(client, sid, 0, 0)
    put_chunk(client, sid, 1, 15_000)
    fake.fail_times = 1
    client.worker.process_one()  # seq 0 fails once, goes to the back
    client.worker.process_one()  # seq 1 is next
    assert client.db.find_chunk(sid, 1)["status"] == "done"
    client.worker.process_one()
    assert client.db.find_chunk(sid, 0)["status"] == "done"


def test_missing_audio_file_fails_cleanly(client, session):
    sid = session["id"]
    put_chunk(client, sid, 0, 0)
    audio_path(client, sid, 0).unlink()
    client.worker.process_one()
    client.worker.process_one()
    assert client.db.find_chunk(sid, 0)["status"] == "failed"


def test_previous_text_is_used_as_prompt(client, session, fake):
    sid = session["id"]
    put_chunk(client, sid, 0, 0)
    put_chunk(client, sid, 1, 15_000)
    client.worker.process_one()
    client.worker.process_one()
    assert fake.calls[0][1] == ""
    assert fake.calls[1][1] == "hello there general kenobi"


def test_segments_poll_after_id(client, session):
    sid = session["id"]
    put_chunk(client, sid, 0, 0)
    client.worker.process_one()
    first = client.get(f"/api/sessions/{sid}/segments").json()
    put_chunk(client, sid, 1, 15_000)
    client.worker.process_one()
    newer = client.get(f"/api/sessions/{sid}/segments", params={"after_id": first[-1]["id"]}).json()
    assert len(first) == 2 and len(newer) == 2
    assert newer[0]["start_ms"] == 15_500


def test_transcript_txt(client, session):
    sid = session["id"]
    put_chunk(client, sid, 0, start_ms=3_600_000)
    client.worker.process_one()
    r = client.get(f"/api/sessions/{sid}/transcript.txt")
    assert r.status_code == 200
    assert "attachment" in r.headers["content-disposition"]
    assert "[01:00:00] hello there" in r.text


def test_gaps_and_pending(client, session):
    sid = session["id"]
    put_chunk(client, sid, 0, 0, 15_000)
    put_chunk(client, sid, 1, 60_000, 15_000)  # capture resumed after a refresh
    d = client.get(f"/api/sessions/{sid}").json()
    assert d["gaps"] == [{"from_ms": 15_000, "to_ms": 60_000}]
    assert d["pending_audio_ms"] == 30_000
    assert d["received_until_ms"] == 75_000
    assert d["next_seq"] == 2
    st = client.get("/api/status").json()
    assert st["queued_chunks"] == 2 and st["queued_audio_ms"] == 30_000


def test_status_reports_speed(client, session):
    put_chunk(client, session["id"], 0, 0)
    client.worker.process_one()
    st = client.get("/api/status").json()
    assert st["speed"] is not None and st["speed"] < 1
    assert st["queued_chunks"] == 0


def test_patch_and_delete_session(client, settings):
    sid = client.post("/api/sessions", json={"keep_audio": True}).json()["id"]
    r = client.patch(f"/api/sessions/{sid}", json={"title": "Algorithms 3", "ended": True}).json()
    assert r["title"] == "Algorithms 3" and r["ended_at"]
    put_chunk(client, sid, 0, 0)
    path = audio_path(client, sid, 0)
    # late uploads after "end" are still accepted (they may come from the browser's backlog)
    assert put_chunk(client, sid, 1, 15_000).status_code == 201
    assert client.delete(f"/api/sessions/{sid}").status_code == 204
    assert not path.exists()
    assert client.get(f"/api/sessions/{sid}").status_code == 404


def test_crash_recovery_requeues_interrupted_chunk(settings, fake):
    app = create_app(settings, fake)
    db = app.state.db
    sid = db.create_session("t", False)["id"]
    p = settings.audio_dir / "x.wav"
    p.write_bytes(b"RIFF")
    db.add_chunk(sid, 0, 0, 15000, str(p))
    db.add_chunk(sid, 1, 15000, 15000, str(p))
    db.claim_next_chunk(settings.max_attempts)  # seq 0 was mid-transcription when the process died
    # seq 1 was on its last attempt when it took the process down with it
    db._conn.execute("UPDATE chunks SET status='processing', attempts=2 WHERE seq=1")

    assert db.recover_interrupted(settings.max_attempts) == 2
    assert db.find_chunk(sid, 0)["status"] == "queued"
    assert db.find_chunk(sid, 1)["status"] == "failed"  # would crash forever otherwise
    assert p.exists()


def test_crash_between_commit_and_delete_cleans_audio(settings, fake):
    app = create_app(settings, fake)
    db, worker = app.state.db, app.state.worker
    sid = db.create_session("t", False)["id"]
    p = settings.audio_dir / "y.wav"
    p.write_bytes(b"RIFF")
    c = db.add_chunk(sid, 0, 0, 15000, str(p))
    db.claim_next_chunk(2)
    db.complete_chunk(c["id"], [(0, 1, "x")], 10)
    worker.cleanup_done_audio()
    assert not p.exists()


def test_worker_thread_survives_model_load_failure(tmp_path, fake):
    settings = Settings(data_dir=tmp_path / "d", start_worker=True, start_summariser=False)
    fake.fail_load = True
    from fastapi.testclient import TestClient
    app = create_app(settings, fake)
    with TestClient(app, base_url="http://localhost") as c:
        sid = c.post("/api/sessions", json={}).json()["id"]
        put_chunk(c, sid, 0, 0)
        for _ in range(50):
            st = c.get("/api/status").json()
            if st["model_state"] == "error":
                break
            time.sleep(0.05)
        assert st["model_state"] == "error"
        assert "model download failed" in st["model_error"]
        assert st["worker_alive"] is True and st["queued_chunks"] == 1
        assert app.state.db.find_chunk(sid, 0)["audio_path"]  # audio safe, waiting


def test_worker_thread_processes_queue(tmp_path, fake):
    settings = Settings(data_dir=tmp_path / "d", start_worker=True, start_summariser=False)
    from fastapi.testclient import TestClient
    app = create_app(settings, fake)
    with TestClient(app, base_url="http://localhost") as c:
        sid = c.post("/api/sessions", json={}).json()["id"]
        for i in range(3):
            put_chunk(c, sid, i, i * 15_000)
        for _ in range(100):
            if c.get(f"/api/sessions/{sid}").json()["chunk_counts"]["done"] == 3:
                break
            time.sleep(0.05)
        assert len(c.get(f"/api/sessions/{sid}/segments").json()) == 6
        assert isinstance(app.state.worker, Worker)
