"""Mistakes seen on a real two-hour lecture, reproduced with made-up lines of
the same shape (no real transcript is used). Each test fails on the checks as
they were before this fix."""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from lectern import checks
from lectern.config import Settings
from lectern.main import create_app
from lectern.summarise import Line, add_spoken_deadlines, clean_section


def lines_of(*texts: str, step: int = 10_000) -> list[Line]:
    return [Line(i * step, t) for i, t in enumerate(texts)]


def clock(ms: int) -> str:
    s = ms // 1000
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def actions(raw_actions: list[dict], lines: list[Line]) -> list[dict]:
    return clean_section({"summary": "S", "actions": raw_actions}, lines)["actions"]


# 1. A vague date made precise ("some day in February … by 4 p.m." becoming "February 4th").

def test_a_vague_date_is_not_made_precise():
    lines = lines_of("Right, about the essay.",
                     "The essay is due on some day in February, by 4 p.m.; I'll confirm which day.")
    out = actions([{"time": clock(10_000), "text": "Submit the essay", "due": "February 4th"}], lines)
    assert len(out) == 1
    due = out[0]["due"].lower()
    assert "4th" not in due and "february" in due and "4pm" in due


@pytest.mark.parametrize("due,line,ok", [
    ("February 4th", "Hand it in on some day in February, by 4 p.m.", False),
    ("4 p.m.", "Hand it in on some day in February, by 4 p.m.", True),
    ("Friday the 9th", "The deadline is Friday the ninth.", True),
    ("Friday 10th", "The deadline is Friday the ninth.", False),
    ("next week", "Read chapter two for next week.", True),
    ("soon", "Read chapter two for next week.", False),
])
def test_due_dates_must_be_said(due, line, ok):
    assert checks.due_supported(due, line) is ok


# 2. "maybe" read as the month May; months inside other words.

@pytest.mark.parametrize("text", [
    "Row two of the worksheet, then: maybe C3 is the ciphertext letter.",
    "The report on the marching band, by the way.",
    "May I ask about the assignment?",
])
def test_words_that_contain_a_month_are_not_dates(text):
    assert not checks.is_deadline(text)
    assert "may" not in checks.due_phrase(text).lower()


@pytest.mark.parametrize("text", ["The essay is due in May.", "Submit the report by 3 March.",
                                  "The exam is on May 14th."])
def test_may_and_march_are_dates_in_date_context(text):
    assert checks.is_deadline(text)


def test_a_chatty_line_mentioning_an_assignment_is_not_an_action():
    lines = lines_of("Let's check the answers.", "Row two of the worksheet, then: maybe C3 is the ciphertext letter.")
    out = actions([{"time": clock(10_000), "text": "Row two of the worksheet, maybe C3 is ciphertext", "due": "may"}], lines)
    assert out == []


# 3. An in-class exercise given a due time in minutes.

@pytest.mark.parametrize("text", [
    "Try parts (a) and (b), then we'll discuss part (c) together.",
    "You've got three minutes for this one.",
    "Work through question two in the next ten minutes.",
])
def test_exercises_timed_in_minutes_are_in_class(text):
    assert checks.is_in_class(text)
    assert not checks.is_deadline(text)


def test_an_action_due_within_minutes_is_dropped():
    lines = lines_of("Here is a worksheet.", "Try parts (a) and (b), then we'll discuss part (c) together.")
    out = actions([{"time": clock(10_000), "text": "Try parts (a) and (b)", "due": "within 5 minutes"}], lines)
    assert out == []


# 4. A student's question taken as the deadline, when the answer said "not
#    then, the end of today"; and the lecturer's own task listed as the students'.

QA = ("Should we hand the report in before Friday and email it?",
      "No, not for Friday. Finish it by the end of today and I'll send comments tomorrow.")


def test_a_question_is_not_a_deadline():
    assert not checks.is_deadline(QA[0])


def test_a_negated_day_is_not_the_due_date():
    assert not checks.due_supported("before Friday", QA[1])
    assert checks.due_phrase(QA[1]) == "by the end of today"


def test_the_answer_to_a_work_question_sets_the_deadline():
    lines = lines_of("So that's the lab.", *QA)
    model = [{"time": clock(10_000), "text": "Hand in the report", "due": "before Friday"},
             {"time": clock(20_000), "text": "Write comments on the report", "due": "after Friday"}]
    out = add_spoken_deadlines(actions(model, lines), lines)
    assert [(a["ts_ms"], a["text"], a["due"]) for a in out] == [
        (20_000, "Hand the report in and email it", "by the end of today")]


def test_the_lecturers_own_tasks_are_not_actions():
    assert checks.is_lecturer_task("Send comments on the report", QA[1])
    assert checks.is_lecturer_task("Get comments from the lecturer", QA[1])  # same task, other verb
    assert not checks.is_lecturer_task("Hand in the report", QA[1])


def test_not_before_keeps_its_not():
    line = "Put your finished code on the portal, not before Saturday 9pm."
    assert checks.due_phrase(line) == "not before Saturday 9pm"
    assert not checks.due_supported("before Saturday 9pm", line)
    assert checks.due_supported("not before Saturday 9pm", line)


# 5. Introductions as a key point, from introductions the detector missed.

@pytest.mark.parametrize("text", [
    "A bit about me: I did my PhD in Manchester and I've been teaching here for six years.",
    "Let me introduce myself and my colleagues.",
    "I'm Sarah, by the way, and this is my colleague Tom.",
    "Could you all introduce yourselves to the person next to you?",
])
def test_more_introductions_are_found(text):
    assert checks.is_introduction(text)


@pytest.mark.parametrize("text,about", [
    ("The lecturer introduced herself and two colleagues", True),
    ("Students introduced themselves", True),
    ("The session began with introductions.", True),
    ("Introducing randomness into the key stream hides patterns", False),
    ("This is Introduction to Cryptography, lecture one", False),
])
def test_items_about_introductions(text, about):
    assert checks.about_introductions(text) is about


def test_introductions_never_reach_key_points_or_summaries():
    lines = lines_of("Good morning.", "Most of you will have seen this before.", "A one-time pad is never reused.")
    raw = {"summary": "The lecturer introduced herself and two colleagues. Then the one-time pad was explained.",
           "key_points": [{"time": clock(10_000), "text": "The lecturer introduced herself and two colleagues"},
                          {"time": clock(20_000), "text": "A one-time pad must never be reused"}]}
    out = clean_section(raw, lines)
    assert [k["text"] for k in out["key_points"]] == ["A one-time pad must never be reused"]
    assert out["summary"] == "Then the one-time pad was explained."


# 6. "Vigenère" misheard as "Virginia": the lecture's vocabulary reaches the model.

class Model:
    model, base_url, host, hosted, name = "m", "http://ollama:11434/v1", "ollama:11434", False, "m"

    def __init__(self, reply: dict):
        self.reply = reply
        self.seen: list[str] = []

    def check(self):
        return "ready", None

    def is_ollama(self):
        return True

    def chat(self, system, user, json_mode=True, max_tokens=800):
        self.seen.append(user)
        return json.dumps(self.reply)


def summarise(tmp_path, model, vocabulary="", times=1) -> dict:
    app = create_app(Settings(data_dir=tmp_path, start_worker=False, start_summariser=False), transcriber=None,
                     llm=model)
    db = app.state.db
    with TestClient(app, base_url="http://localhost") as c:
        sid = db.create_session("Ciphers", False, vocabulary=vocabulary)["id"]
        ch = db.add_chunk(sid, 0, 0, 30_000, "/none")
        db.complete_chunk(ch["id"], [(0, 9000, "The Virginia cipher uses a keyword to hide messages.")], 1)
        for _ in range(times):
            c.post(f"/api/sessions/{sid}/summaries", json={})
            app.state.summariser.run_job(db.claim_next_summary())
        return {"result": json.loads(db.latest_summary(sid, status="done")["result"]),
                "cache": [r["result"] for r in db._all("SELECT result FROM summary_cache")]}


def test_the_vocabulary_reaches_the_summary_model(tmp_path):
    model = Model({"summary": "The Vigenère cipher.", "key_points": [], "definitions": [], "actions": [],
                   "questions": []})
    summarise(tmp_path, model, vocabulary="Vigenère cipher, Kasiski examination")
    assert "Vigenère cipher, Kasiski examination" in model.seen[0]
    assert "misheard" in model.seen[0]


# The section cache keeps the model's raw reply, so improved checks apply to it.

def test_cached_sections_are_checked_again(tmp_path):
    model = Model({"summary": "S.", "key_points": [
        {"time": "00:00:00", "text": "Students introduced themselves"},
        {"time": "00:00:00", "text": "The cipher uses a keyword"}], "definitions": [], "actions": [],
        "questions": []})
    out = summarise(tmp_path, model, times=2)
    assert len(model.seen) == 1  # the second summary came from the cache
    assert [k["text"] for k in out["result"]["key_points"]] == ["The cipher uses a keyword"]
    assert "Students introduced themselves" in out["cache"][0]  # the raw reply, checked on every use


def test_changing_the_vocabulary_asks_the_model_again(tmp_path):
    model = Model({"summary": "S.", "key_points": [], "definitions": [], "actions": [], "questions": []})
    app = create_app(Settings(data_dir=tmp_path, start_worker=False, start_summariser=False), transcriber=None,
                     llm=model)
    db = app.state.db
    with TestClient(app, base_url="http://localhost") as c:
        sid = db.create_session("Ciphers", False)["id"]
        ch = db.add_chunk(sid, 0, 0, 30_000, "/none")
        db.complete_chunk(ch["id"], [(0, 9000, "The Virginia cipher uses a keyword.")], 1)
        for vocab in ("", "Vigenère cipher"):
            db.update_session(sid, vocabulary=vocab)
            c.post(f"/api/sessions/{sid}/summaries", json={})
            app.state.summariser.run_job(db.claim_next_summary())
    assert len(model.seen) == 2


def test_a_students_deadline_on_the_lecturers_line_is_kept():
    line = "I'll upload the coursework brief tonight, and the coursework is due on Friday."
    out = actions([{"time": clock(10_000), "text": "Submit the coursework", "due": "Friday"}],
                  lines_of("Next, the coursework.", line))
    assert [(a["text"], a["due"]) for a in out] == [("Submit the coursework", "Friday")]


@pytest.mark.parametrize("text,vocab,want", [
    ("The Virginia cipher uses a keyword.", "Vigenère cipher", "The Vigenère cipher uses a keyword."),
    ("So the virginia cipher, again.", "Vigenère cipher", "So the virginia cipher, again."),  # not capitalised
    ("The Polybius cipher uses a grid.", "Playfair cipher", "The Polybius cipher uses a grid."),  # a different cipher
    ("The Caesar cipher shifts letters.", "Vigenère cipher, Caesar cipher", "The Caesar cipher shifts letters."),
    ("Virginia is a state.", "Vigenère cipher", "Virginia is a state."),  # not followed by "cipher"
    ("Use the Kasisky examination.", "Kasiski examination", "Use the Kasiski examination."),
    ("The Virginia cipher.", "", "The Virginia cipher."),
])
def test_misheard_terms_are_respelled_from_the_vocabulary(text, vocab, want):
    assert checks.respell(text, vocab) == want


def test_the_model_reads_the_respelled_text(tmp_path):
    model = Model({"summary": "S.", "key_points": [], "definitions": [], "actions": [], "questions": []})
    summarise(tmp_path, model, vocabulary="Vigenère cipher")
    assert "The Vigenère cipher uses a keyword" in model.seen[0] and "Virginia" not in model.seen[0]
