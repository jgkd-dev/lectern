"""Summary quality: the checks in code that catch what small models get wrong
(missed deadlines, in-class exercises as actions, introductions, everyday words
defined, answered questions kept, wrong timestamps, missing topics).

Everything runs on the made-up lecture in fake_lecture.py, with a fake model
that makes those mistakes on purpose. No real lecture is used.
"""

from __future__ import annotations

import json
import re

import pytest
from fastapi.testclient import TestClient

from . import fake_lecture
from lectern import checks
from lectern.config import Settings
from lectern.main import create_app
from lectern.summarise import Line, add_spoken_deadlines, clean_section, cover_terms, place

LINES = fake_lecture.build()
AT = fake_lecture.beat_ms(LINES)
B = fake_lecture.BEATS


# the checks on their own ---------------------------------------------------

@pytest.mark.parametrize("beat,due", [
    ("deadline_same_day", "by five o'clock today"),
    ("coursework", "noon on Friday the ninth of January"),
    ("reading", "for next week"),
    ("signup", "by Wednesday"),
])
def test_spoken_deadlines_are_found(beat, due):
    assert checks.is_deadline(B[beat])
    assert checks.due_phrase(B[beat]) == due


def test_only_those_lines_are_deadlines():
    found = {t for _, t in LINES if checks.is_deadline(t)}
    assert found == {B[b] for b in fake_lecture.ACTIONS_WANTED}


@pytest.mark.parametrize("text", [
    B["exercise_1"], B["exercise_2"], "Try this now with the person next to you.",
    "Discuss with your neighbour for two minutes.",
])
def test_in_class_exercises_are_not_work_to_do(text):
    assert checks.is_in_class(text) and not checks.is_deadline(text)


def test_work_already_handed_in_is_not_to_do():
    assert checks.is_past_work(B["past_work"]) and not checks.is_deadline(B["past_work"])
    # "from last week" does not make a deadline today past
    assert not checks.is_past_work(B["deadline_same_day"])


def test_introductions_are_found_and_hidden():
    intros = {t for _, t in LINES if checks.is_introduction(t)}
    # The lecturer's invitation to introduce yourselves is left out too.
    assert intros == {B["intro_student_1"], B["intro_student_2"],
                      "Before we start, I like to have a couple of you introduce yourselves, so we get to know "
                      "each other a little."}
    assert checks.redact(B["intro_student_1"]) == checks.LEFT_OUT
    assert checks.redact(B["vigenere_def"]) == B["vigenere_def"]


def test_definitions_need_a_definition_and_a_subject_term():
    texts = [t for _, t in LINES]
    for term in ("Vigenère cipher", "Kasiski examination", "one-time pad", "frequency analysis", "Caesar cipher"):
        assert not checks.is_everyday(term) and checks.is_defined_in(term, texts), term
    for term in ("message", "alphabet", "neighbour", "lab report", "slides"):
        assert checks.is_everyday(term), term


@pytest.mark.parametrize("beat,open_", [
    ("resolved_q_1", False), ("resolved_q_2", False), ("resolved_q_3", False),
    ("open_q_1", True), ("open_q_2", True),
])
def test_questions_answered_straight_away_are_not_open(beat, open_):
    texts = [t for _, t in LINES]
    i = texts.index(B[beat])
    assert checks.question_left_open(texts[i], texts[i + 1:i + 3]) is open_


@pytest.mark.parametrize("question,open_", [
    ("So how do you defeat frequency analysis? You stop using a single shift for the whole message.", False),
    ("Can everyone at the back hear me all right?", False),
    ("Any questions? Yes?", False),
    ("Is that making sense so far?", False),
    (B["open_q_1"], True),
])
def test_questions_answered_on_the_same_line_or_about_the_room_are_not_open(question, open_):
    assert checks.question_left_open(question, ["Let me move on."]) is open_


@pytest.mark.parametrize("text", ["None", "N/A", "none.", "Nothing", "No actions were given", "-"])
def test_a_model_saying_nothing_is_not_an_item(text):
    lines = [Line(0, "Read chapter two for next week."), Line(10_000, "That is all.")]
    raw = {"summary": "S", "actions": [{"time": "00:00:00", "text": text, "due": ""}],
           "questions": [{"time": "00:00:00", "text": text}]}
    out = clean_section(raw, lines)
    assert out["actions"] == [] and out["questions"] == []


def test_things_that_are_not_work_are_not_actions():
    lines = section("open_q_2", "resolved_q_3")
    raw = {"summary": "S", "actions": [
        {"time": clock(AT["open_q_2"]), "text": "Think about what happens if you use the same pad twice", "due": ""},
        {"time": clock(AT["resolved_q_3"]), "text": "Will the exam be open book?", "due": ""},
        {"time": clock(AT["injection"] + 1), "text": "Don't worry, we'll come back to it in the lab", "due": ""},
        {"time": clock(AT["signup"]), "text": "Sign up for a lab slot", "due": "00:05:00"},
        {"time": clock(AT["coursework"]), "text": "Do coursework one", "due": "soon"},
        # Another line's deadline, sharing only "on", "the" and "of" with this one.
        {"time": clock(AT["reading"]), "text": "Read chapter three", "due": "noon on Friday the ninth of January"}]}
    out = clean_section(raw, lines)
    assert sorted((a["ts_ms"], a["due"]) for a in out["actions"]) == [
        (AT["coursework"], "noon on Friday the ninth of January"), (AT["reading"], "for next week"),
        (AT["signup"], "by Wednesday")]


def test_a_reply_cut_off_twice_keeps_its_complete_items():
    from lectern.llm import LLMError
    from lectern.summarise import Summariser

    loop = '{"summary": "S", "key_points": [' + ", ".join(
        '{"time": "00:00:01", "text": "the same point"}' for _ in range(40)) + ', {"time": "00:0'
    calls = []

    class Looping:
        def chat(self, system, user, json_mode=True, max_tokens=800):
            calls.append(user)
            raise LLMError("the reply was cut off", partial=loop)

    s = Summariser(None, Looping(), Settings())
    out = s._call("system", "user")
    assert out["summary"] == "S" and len(out["key_points"]) == 40
    assert "too long and repeated itself" in calls[1]
    lines = [Line(0, "the same point"), Line(5_000, "more")]
    assert len(clean_section(out, lines)["key_points"]) == 12  # capped; duplicates merge later


# the summariser's steps ----------------------------------------------------

def test_a_nearby_but_wrong_timestamp_is_corrected():
    lines = [Line(0, "Welcome back."), Line(10_000, "The Vigenère cipher uses a keyword to set each shift."),
             Line(20_000, "Let me move to the next slide."), Line(30_000, "Any questions so far?")]
    # The model names the line after the one the point comes from.
    assert place("00:00:20", "The Vigenère cipher uses a keyword for the shifts", lines) == 10_000
    # A good time is kept, even when another line shares a word or two.
    assert place("00:00:30", "Questions so far", lines) == 30_000


def section(lo: str, hi: str) -> list[Line]:
    """The made-up lecture between two beats, inclusive."""
    a, b = AT[lo], AT[hi]
    return [Line(ms, t) for ms, t in LINES if a <= ms <= b]


def clock(ms: int) -> str:
    s = ms // 1000
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def test_clean_section_drops_what_the_model_got_wrong():
    lines = section("resolved_q_2", "open_q_1")
    raw = {"summary": "Frequency analysis and the Vigenère cipher.",
           "key_points": [{"time": clock(AT["vigenere_def"]), "text": "The Vigenère cipher uses a keyword"}],
           "definitions": [
               {"time": clock(AT["vigenere_def"]), "term": "Vigenère cipher", "definition": "a polyalphabetic cipher"},
               {"time": clock(AT["exercise_2"]), "term": "message", "definition": "what you send"},
               {"time": clock(AT["exercise_2"]), "term": "Babbage", "definition": "a mathematician"}],
           "actions": [
               {"time": clock(AT["exercise_2"]), "text": "Encrypt your first name with the keyword LEMON", "due": ""},
               {"time": clock(AT["deadline_same_day"]), "text": "Hand in the lab report", "due": ""}],
           "questions": [
               {"time": clock(AT["resolved_q_2"]), "text": "Why does frequency analysis break the Caesar cipher?"},
               {"time": clock(AT["open_q_1"]), "text": "Who broke the Vigenère cipher first, Babbage or Kasiski?"}]}
    out = clean_section(raw, lines)
    assert [d["term"] for d in out["definitions"]] == ["Vigenère cipher"]
    assert [(a["text"], a["due"], a["ts_ms"]) for a in out["actions"]] == [
        ("Hand in the lab report", "by five o'clock today", AT["deadline_same_day"])]
    assert [q["ts_ms"] for q in out["questions"]] == [AT["open_q_1"]]


def test_nothing_is_taken_from_an_introduction():
    lines = section("intro_student_1", "past_work")
    raw = {"summary": "Introductions.", "key_points": [
        {"time": clock(AT["intro_student_1"]), "text": "Priya Okafor works part-time at a cafe"},
        {"time": clock(AT["past_work"]), "text": "The practice quiz marks are online"}],
        "actions": [{"time": clock(AT["past_work"]), "text": "Hand in the practice quiz", "due": ""}]}
    out = clean_section(raw, lines)
    assert [k["text"] for k in out["key_points"]] == ["The practice quiz marks are online"]
    assert out["actions"] == []


def test_missed_deadlines_are_added_once():
    lines = [Line(ms, t) for ms, t in LINES]
    have = [{"text": "Read chapter three of the textbook", "due": "next week", "ts_ms": AT["reading"]}]
    out = add_spoken_deadlines(have, lines)
    assert [a["ts_ms"] for a in out] == sorted(AT[b] for b in fake_lecture.ACTIONS_WANTED)
    same_day = next(a for a in out if a["ts_ms"] == AT["deadline_same_day"])
    assert same_day["text"].startswith("Your lab report from last week has to be in")
    assert same_day["due"] == "by five o'clock today"
    assert add_spoken_deadlines(out, lines) == out  # nothing added twice


def test_named_methods_reach_the_key_points():
    defs = [{"term": "plaintext", "definition": "the readable message", "ts_ms": 1},
            {"term": "Vigenère cipher", "definition": "a polyalphabetic cipher", "ts_ms": AT["vigenere_def"]},
            {"term": "Caesar cipher", "definition": "a fixed shift", "ts_ms": 5}]
    kps = [{"text": "The Caesar cipher shifts every letter", "ts_ms": 5}]
    out = cover_terms(kps, "A lecture on ciphers.", defs, candidates=[])
    texts = [k["text"] for k in out]
    assert "Vigenère cipher: a polyalphabetic cipher" in texts
    assert not any(t.startswith("plaintext") for t in texts)  # a single plain word stays a definition
    assert len(out) == 2


# the whole pipeline, with a model that makes the mistakes on purpose --------

class CarelessModel:
    """Makes the mistakes seen on real lectures: misses a deadline said in
    passing, lists in-class exercises and handed-in work as actions, defines
    everyday words, keeps answered questions, gives the next line's time, and
    the merge keeps just one key point."""

    name = "careless"
    model = "careless"
    base_url = "http://ollama:11434/v1"
    host = "ollama:11434"
    hosted = False

    def __init__(self):
        self.seen: list[str] = []

    def check(self):
        return "ready", None

    def is_ollama(self):
        return True

    def chat(self, system, user, json_mode=True, max_tokens=800):
        self.seen.append(user)
        if "Candidate key points" in user:
            return json.dumps({"summary": "A lecture on classical ciphers.", "key_points": ["K1"]})
        rows = re.findall(r"^\[(\d\d:\d\d:\d\d)\] (.*)$", user, re.M)
        nxt = lambda n: rows[min(n + 1, len(rows) - 1)][0]  # noqa: E731
        out = {"summary": f"This part covers: {rows[0][1][:80]}", "key_points": [], "definitions": [],
               "actions": [], "questions": []}
        for n, (t, text) in enumerate(rows):
            low = text.lower()
            if n < 2:
                out["key_points"].append({"time": nxt(n), "text": text})
            m = re.match(r"^(?:The|A|An) ([\w'è-]+ [\w'è-]+) is ", text)
            if m:
                out["definitions"].append({"time": nxt(n), "term": m.group(1), "definition": text})
                out["key_points"].append({"time": nxt(n), "text": text})
            if "message" in low and not out["definitions"]:
                out["definitions"].append({"time": t, "term": "message", "definition": "something you send"})
            if any(w in low for w in ("now", "handed in", "read chapter", "sign up")) and "lab report" not in low:
                out["actions"].append({"time": nxt(n), "text": text, "due": ""})
            if "?" in text:
                out["questions"].append({"time": t, "text": text})
        return json.dumps(out)


@pytest.fixture(scope="module")
def careless(tmp_path_factory):
    model = CarelessModel()
    settings = Settings(data_dir=tmp_path_factory.mktemp("q"), start_worker=False, start_summariser=False,
                        llm_auto_pull=False)
    app = create_app(settings, transcriber=None, llm=model)
    db = app.state.db
    with TestClient(app, base_url="http://localhost") as client:
        sid = db.create_session("Ciphers", False)["id"]
        chunk = db.add_chunk(sid, 0, 0, LINES[-1][0] + 10_000, "/none")
        ends = [ms for ms, _ in LINES[1:]] + [LINES[-1][0] + 5000]
        db.complete_chunk(chunk["id"], [(ms, end, t) for (ms, t), end in zip(LINES, ends)], 1)
        assert client.post(f"/api/sessions/{sid}/summaries", json={}).status_code == 202
        job = db.claim_next_summary()
        app.state.summariser.run_job(job)
        done = db.get_summary(job["id"])
    assert done["status"] == "done", done["error"]
    result = json.loads(done["result"])
    return model, result, fake_lecture.score(result, LINES)


def test_careless_model_never_sees_introductions(careless):
    model, _, report = careless
    sent = "\n".join(model.seen)
    assert "Priya" not in sent and "Brennan" not in sent and checks.LEFT_OUT in sent
    assert report["personal_details"] == []


def test_careless_model_is_told_where_deadlines_are(careless):
    model, _, _ = careless
    hinted = [u for u in model.seen if "may set work or a deadline" in u]
    assert any(clock(AT["deadline_same_day"]) in u for u in hinted)


def test_careless_model_still_gives_the_right_actions(careless):
    _, _, report = careless
    assert report["actions_missed"] == [] and report["actions_wrong"] == []


def test_careless_model_still_gives_the_right_questions_and_definitions(careless):
    _, result, report = careless
    assert report["questions_wrong"] == [] and report["questions_kept"] == list(fake_lecture.QUESTIONS_WANTED)
    assert "message" not in [d["term"] for d in result["definitions"]]


def test_careless_model_timestamps_are_corrected(careless):
    _, _, report = careless
    assert report["timestamps_off"] == []


def test_careless_model_key_points_name_the_vigenere_cipher(careless):
    _, result, report = careless
    assert "Vigenère" not in report["topics_missed"]
    starts = [k["ts_ms"] for k in result["key_points"]]
    assert starts == sorted(starts) and starts[-1] > 90 * 60_000  # covers the whole lecture
