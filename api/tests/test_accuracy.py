"""Transcription accuracy features: phantom "Thank you"s over silence, the
per-session vocabulary (and its echo), switching models only once the new one
is downloaded and loaded, and re-transcribing kept audio into a separate
version while the original transcript stays as it is. No real model is used
here; tests/test_whisper_real.py runs the real one."""

from __future__ import annotations

import sqlite3
import threading
import wave
from types import SimpleNamespace

import pytest

from lectern.config import Settings
from lectern.db import Database
from lectern.main import clean_vocabulary
from lectern.models import CHOICE_FILE, ModelManager, saved_choice
from lectern.transcriber import (Segment, WhisperTranscriber, is_echo, is_phantom, is_stock_phrase,
                                 speech_share, vocabulary_hotwords)

from .conftest import FakeTranscriber, put_chunk

VOCAB = "Vigenère cipher, Kasiski examination, one-time pad, Kerckhoffs"


# phantom phrases --------------------------------------------------------------

@pytest.mark.parametrize("text", ["Thank you.", "Thank you. Thank you.", "Thanks for watching!",
                                  "thank you very much", "...", "♪", "you"])
def test_stock_phrases(text):
    assert is_stock_phrase(text)


@pytest.mark.parametrize("text", ["Thank you for coming to the lecture on ciphers.", "You shift each letter."])
def test_real_sentences_are_not_stock_phrases(text):
    assert not is_stock_phrase(text)


def test_thank_you_over_silence_is_dropped_but_said_aloud_is_kept():
    speech = [(0.0, 4.0)]
    # Over silence (no speech detected under it): dropped.
    assert is_phantom("Thank you.", 10.0, 11.0, speech, no_speech_prob=0.1, avg_logprob=-0.2)
    # Clearly spoken and confident: kept.
    assert not is_phantom("Thank you.", 2.0, 3.0, speech, no_speech_prob=0.05, avg_logprob=-0.2)
    # Spoken region, but Whisper itself was unsure: dropped.
    assert is_phantom("Thank you.", 2.0, 3.0, speech, no_speech_prob=0.6, avg_logprob=-0.2)
    assert is_phantom("Thank you.", 2.0, 3.0, speech, no_speech_prob=0.05, avg_logprob=-1.1)
    # The same phrase again straight after itself: dropped.
    assert is_phantom("Thank you.", 2.0, 3.0, speech, 0.05, -0.2, previous="Thank you.")
    # Not a stock phrase: never dropped here.
    assert not is_phantom("Read chapter three.", 10.0, 11.0, speech, 0.9, -2.0)


def test_speech_share():
    assert speech_share(0, 10, [(0, 5)]) == 0.5
    assert speech_share(0, 10, []) == 0.0
    assert speech_share(2, 2, [(0, 5)]) == 0.0


# vocabulary -------------------------------------------------------------------

def test_vocabulary_is_cleaned_into_terms():
    assert clean_vocabulary("Vigenère cipher,\nKasiski examination; one-time pad,, ") == \
        "Vigenère cipher, Kasiski examination, one-time pad"
    assert clean_vocabulary("x‮\u0007y") == "xy"
    assert clean_vocabulary(None) is None
    assert vocabulary_hotwords("a; b\nc") == "a, b, c"


@pytest.mark.parametrize("text", [
    "Vigenère cipher, Kasiski examination, one-time pad, Kerckhoffs",
    "Vigenère cipher, Kasiski examination, one-time pad.",
    "Kasiski examination, one time pad, Vigenère cipher",
])
def test_the_vocabulary_list_copied_into_the_transcript_is_an_echo(text):
    assert is_echo(text, VOCAB, heard=1.0)


@pytest.mark.parametrize("text", [
    "The Vigenère cipher was broken by the Kasiski examination.",
    "So the one-time pad is perfectly secure if the key is never reused.",
    "Kerckhoffs said the key is the only secret.",
])
def test_sentences_that_use_the_terms_are_kept(text):
    assert not is_echo(text, VOCAB, heard=1.0)


def test_two_terms_alone_over_little_speech_are_an_echo():
    assert is_echo("Vigenère cipher, Kasiski examination", VOCAB, heard=0.2)
    assert not is_echo("Vigenère cipher, Kasiski examination", VOCAB, heard=0.9)


class FakeModel:
    """Stands in for faster-whisper's WhisperModel: returns canned segments
    and records the options it was given."""

    def __init__(self, segments):
        self.segments = segments
        self.kwargs: dict = {}

    def transcribe(self, audio, **kwargs):
        self.kwargs = kwargs
        return iter(self.segments), None


def seg(start, end, text, no_speech=0.05, logprob=-0.3):
    return SimpleNamespace(start=start, end=end, text=text, no_speech_prob=no_speech, avg_logprob=logprob)


def test_whisper_output_is_filtered_and_given_the_hotwords():
    t = WhisperTranscriber(Settings())
    t._model = FakeModel([
        seg(0.0, 3.0, " The Vigenère cipher uses a keyword."),
        seg(3.0, 4.0, " Vigenère cipher, Kasiski examination, one-time pad, Kerckhoffs"),  # echo
        seg(9.0, 10.0, " Thank you."),  # over silence
        seg(10.0, 11.0, " Thank you."),
    ])
    out = t._run(None, 0.0, "", speech=[(0.0, 4.0)], hotwords=vocabulary_hotwords(VOCAB), vocabulary=VOCAB)
    assert [s.text for s in out] == ["The Vigenère cipher uses a keyword."]
    assert t._model.kwargs["hotwords"] == VOCAB
    assert t._model.kwargs["hallucination_silence_threshold"] == 2.0
    assert t._model.kwargs["vad_filter"] is True


def test_silence_is_never_sent_to_whisper(tmp_path):
    path = tmp_path / "silence.wav"
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"\0\0" * 16000 * 5)
    t = WhisperTranscriber(Settings(), "small.en")
    assert t.transcribe(path, hotwords=VOCAB) == []
    assert t._model is None  # not even loaded


def test_the_sessions_vocabulary_reaches_whisper(client, fake):
    sid = client.post("/api/sessions", json={"title": "Ciphers", "vocabulary": "Vigenère;Kasiski"}).json()["id"]
    assert client.get(f"/api/sessions/{sid}").json()["vocabulary"] == "Vigenère, Kasiski"
    assert put_chunk(client, sid, 0, 0).status_code == 201
    client.worker.process_one()
    # Changed mid-lecture: used from the next chunk on.
    assert client.patch(f"/api/sessions/{sid}", json={"vocabulary": "one-time pad"}).status_code == 200
    put_chunk(client, sid, 1, 15000)
    client.worker.process_one()
    assert fake.hotwords == ["Vigenère, Kasiski", "one-time pad"]


def test_an_older_database_gains_the_vocabulary_column(tmp_path):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    old.execute("""CREATE TABLE sessions (id TEXT PRIMARY KEY, title TEXT NOT NULL, created_at TEXT NOT NULL,
                   ended_at TEXT, keep_audio INTEGER NOT NULL DEFAULT 0)""")
    old.execute("INSERT INTO sessions VALUES ('s1', 'Old lecture', '2026-12-01T09:00:00Z', NULL, 0)")
    old.commit()
    old.close()
    db = Database(path)
    s = db.get_session("s1")
    assert s["title"] == "Old lecture" and s["vocabulary"] == ""
    db.close()


# switching models -------------------------------------------------------------

class NamedFake(FakeTranscriber):
    def __init__(self, name, text):
        super().__init__()
        self.name = name
        self.result = [Segment(0.5, 2.0, text)]
        self.loaded = False

    def load(self):
        self.loaded = True


def test_a_model_is_downloaded_and_loaded_before_the_worker_gets_it(client, tmp_path):
    worker = client.worker
    worker.transcriber = NamedFake("small.en", "from small")
    gate = threading.Event()
    events = []

    def fetch(name):
        events.append(("download", name))
        gate.wait(5)  # a slow download

    def make(name):
        events.append(("make", name))
        return NamedFake(name, "from medium")

    def hand_over(model):
        events.append(("hand over", model.name, model.loaded))
        worker.hand_over(model)

    m = ModelManager(tmp_path, "small.en", hand_over=hand_over, make=make,
                     downloaded=lambda name: False, fetch=fetch, progress_bytes=lambda name: 765_000_000)
    assert m.switch("medium.en")
    assert m.status()["state"] == "downloading" and m.status()["progress"] == 0.5
    assert not m.switch("large-v3-turbo")  # one switch at a time

    # While it downloads, live transcription carries on with the old model.
    sid = client.post("/api/sessions", json={"title": "x"}).json()["id"]
    put_chunk(client, sid, 0, 0)
    worker._take_new_model()
    worker.process_one()
    gate.set()
    m.wait()
    put_chunk(client, sid, 1, 15000)
    worker._take_new_model()  # between chunks
    worker.process_one()
    texts = [s["text"] for s in client.get(f"/api/sessions/{sid}/segments").json()]
    assert texts == ["from small", "from medium"]
    assert events == [("download", "medium.en"), ("make", "medium.en"), ("hand over", "medium.en", True)]
    assert m.current == "medium.en" and m.state is None
    assert saved_choice(tmp_path, "small.en") == "medium.en"


def test_a_failed_download_keeps_the_old_model(tmp_path):
    handed = []

    def fetch(name):
        raise OSError("network is down")

    m = ModelManager(tmp_path, "small.en", hand_over=handed.append, make=lambda n: NamedFake(n, ""),
                     downloaded=lambda name: False, fetch=fetch)
    m.switch("medium.en")
    m.wait()
    assert handed == [] and m.current == "small.en"
    assert m.state == "error" and "network is down" in m.error
    assert not (tmp_path / CHOICE_FILE).exists()


def test_saved_choice_ignores_unknown_names(tmp_path):
    (tmp_path / CHOICE_FILE).write_text("not-a-model\n")
    assert saved_choice(tmp_path, "small.en") == "small.en"


def test_model_api(client):
    r = client.get("/api/models").json()
    assert r["current"] == "fake"
    assert {m["name"] for m in r["models"]} >= {"small.en", "medium.en", "large-v3-turbo"}
    assert client.post("/api/model", json={"name": "huge"}).status_code == 422
    models = client.app.state.models
    models._downloaded = lambda name: True
    models._make = lambda name: NamedFake(name, "")
    assert client.post("/api/model", json={"name": "base.en"}).status_code == 202
    models.wait()
    assert client.get("/api/status").json()["model_switch"]["current"] == "base.en"


# re-transcription -------------------------------------------------------------

@pytest.fixture
def kept(client):
    """A two-chunk lecture whose audio was kept, transcribed by the live model."""
    client.worker.transcriber = NamedFake("small.en", "original text")
    sid = client.post("/api/sessions", json={"title": "Kept", "keep_audio": True}).json()["id"]
    for seq in range(2):
        put_chunk(client, sid, seq, seq * 15000)
        client.worker.process_one()
    client.worker.make_transcriber = lambda name: NamedFake(name, f"better text from {name}")
    client.worker.model_ready = lambda name: True
    return sid


def test_retranscribing_makes_a_new_version_and_keeps_the_original(client, kept):
    original = client.get(f"/api/sessions/{kept}/segments").json()
    v = client.post(f"/api/sessions/{kept}/versions", json={"model": "medium.en"}).json()
    assert v["status"] == "queued" and v["chunks_total"] == 2
    assert client.post(f"/api/sessions/{kept}/versions", json={"model": "medium.en"}).status_code == 409
    while client.worker.retranscribe_one():
        pass
    v = client.get(f"/api/sessions/{kept}/versions").json()[0]
    assert v["status"] == "done" and v["chunks_done"] == 2
    texts = [s["text"] for s in client.get(f"/api/sessions/{kept}/versions/{v['id']}/segments").json()]
    assert texts == ["better text from medium.en"] * 2
    assert client.get(f"/api/sessions/{kept}/segments").json() == original  # untouched
    md = client.get(f"/api/sessions/{kept}/export.md", params={"version": v["id"]}).text
    assert "better text from medium.en" in md and "original text" not in md
    assert "original text" in client.get(f"/api/sessions/{kept}/transcript.txt").text


def test_live_audio_goes_before_retranscription(client, kept):
    client.post(f"/api/sessions/{kept}/versions", json={"model": "medium.en"})
    live = client.post("/api/sessions", json={"title": "Live"}).json()["id"]
    put_chunk(client, live, 0, 0)
    # One turn of the worker loop: the live chunk first.
    assert client.worker.process_one() or client.worker.retranscribe_one()
    assert client.get(f"/api/sessions/{live}/segments").json()
    assert client.get(f"/api/sessions/{kept}/versions").json()[0]["chunks_done"] == 0


def test_retranscription_waits_for_its_model_to_download(client, kept):
    client.worker.model_ready = lambda name: False
    client.post(f"/api/sessions/{kept}/versions", json={"model": "large-v3-turbo"})
    assert client.worker.retranscribe_one() is False
    assert client.get(f"/api/sessions/{kept}/versions").json()[0]["status"] == "queued"


def test_retranscription_needs_kept_audio_and_a_known_model(client, session):
    put_chunk(client, session["id"], 0, 0)
    client.worker.process_one()  # audio deleted after transcription
    r = client.post(f"/api/sessions/{session['id']}/versions", json={"model": "medium.en"})
    assert r.status_code == 409 and "not kept" in r.json()["detail"]
    assert client.post(f"/api/sessions/{session['id']}/versions", json={"model": "x"}).status_code == 422


def test_a_retranscription_can_be_cancelled(client, kept):
    v = client.post(f"/api/sessions/{kept}/versions", json={"model": "medium.en"}).json()
    r = client.post(f"/api/sessions/{kept}/versions/{v['id']}/cancel").json()
    assert r["status"] == "cancelled"
    assert client.worker.retranscribe_one() is False


def test_versions_belong_to_their_session(client, kept, session):
    v = client.post(f"/api/sessions/{kept}/versions", json={"model": "medium.en"}).json()
    assert client.get(f"/api/sessions/{session['id']}/versions/{v['id']}/segments").status_code == 404
    assert client.get(f"/api/sessions/{session['id']}/transcript.txt",
                      params={"version": v["id"]}).status_code == 404


def test_a_model_downloaded_for_retranscription_is_fetched_once(tmp_path):
    fetched = []
    m = ModelManager(tmp_path, "small.en", hand_over=lambda t: None, make=lambda n: NamedFake(n, ""),
                     downloaded=lambda name: False, fetch=fetched.append)
    assert m.ready("medium.en") is False  # starts the download
    for _ in range(50):
        if m.fetching.get("medium.en") == "done":
            break
        threading.Event().wait(0.02)
    assert m.ready("medium.en") is True and m.ready("medium.en") is True
    assert fetched == ["medium.en"]


def test_a_failed_download_for_retranscription_is_reported_once(tmp_path):
    def fail(name):
        raise OSError("disk full")

    m = ModelManager(tmp_path, "small.en", hand_over=lambda t: None, make=lambda n: NamedFake(n, ""),
                     downloaded=lambda name: False, fetch=fail)
    m.ready("medium.en")
    for _ in range(50):
        if m.fetching.get("medium.en", "").startswith("error"):
            break
        threading.Event().wait(0.02)
    with pytest.raises(RuntimeError, match="disk full"):
        m.ready("medium.en")
    assert "medium.en" not in m.fetching  # a new request may try again
