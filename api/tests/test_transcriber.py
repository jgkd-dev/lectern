from lectern.config import Settings
from lectern.transcriber import uncovered


def test_nothing_missing():
    speech = [(0.1, 3.4), (3.6, 6.9)]
    segs = [(0.1, 3.1), (3.6, 6.8)]
    assert uncovered(speech, segs) == []


def test_finds_the_tail_whisper_skipped():
    # Real case: Whisper returned only the first sentence of a 15 s chunk.
    speech = [(0.11, 3.44), (3.6, 6.9), (7.66, 13.52), (13.55, 15.0)]
    gaps = uncovered(speech, [(0.11, 3.11)])
    assert len(gaps) == 1
    s, e = gaps[0]
    assert 3.4 <= s <= 3.7 and e == 15.0


def test_finds_a_hole_in_the_middle():
    speech = [(0, 4), (5, 9), (10, 14)]
    gaps = uncovered(speech, [(0, 4), (10, 14)])
    assert gaps == [(5, 9)]


def test_ignores_short_blips():
    assert uncovered([(0, 4), (4.5, 5.0)], [(0, 4)]) == []


def test_no_speech_no_gaps():
    assert uncovered([], [(0, 2)]) == []
    assert uncovered([], []) == []


def test_prompt_context_off_by_default():
    assert Settings().whisper_prompt_context is False
