"""Checks on lecture text that small models get wrong, done in code so they
hold whatever the model writes.

- Self-introductions ("my name is…, I live in…") are hidden from the model, so
  no one's personal details reach a summary. There are no speaker labels, so a
  student's introduction cannot be told from the lecturer's.
- Deadlines said in passing are found in the transcript itself, so a summary
  cannot miss them, and exercises done in class or work already handed in are
  not listed as things to do.
- Definitions are kept only when the lecturer defined the term; questions only
  when they were left open.

The patterns are English and deliberately conservative: when unsure, they leave
the model's answer alone.
"""

from __future__ import annotations

import re

_DAYS = "monday|tuesday|wednesday|thursday|friday|saturday|sunday"
_MONTHS = "january|february|march|april|may|june|july|august|september|october|november|december"
_NUMS = r"\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve"

# "my name is", "I live in", "I work part-time at", "I'm twenty-four"
_INTRO = re.compile(
    r"\b(my name is|my name's|i'm called|call me|years old|i live in|i'm from|i am from|i come from"
    r"|i work (?:part[- ]time |full[- ]time )?(?:at|for|in)|i'm studying|i'm doing (?:a|an|this|the)"
    r"|i'm (?:twenty|thirty|forty|eighteen|nineteen|\d{2})\b)", re.I)

# Something to do: hand-ins, reading, sign-ups, exams.
_WORK = re.compile(
    r"\b(due|deadline|hand (?:it |them |this )?in|submit|submission|(?:has|have|must|needs?) to be in"
    r"|sign up|register|read (?:chapter|section|pages?|the|up)|reading|homework|coursework|assignment"
    r"|report|essay|worksheet|problem sheet|quiz|presentation|prepare|exam)\b", re.I)

# When: today, by five o'clock, next week, Friday the ninth of January…
_WHEN = re.compile(
    rf"\b(today|tonight|this (?:morning|afternoon|evening|week)|tomorrow|(?:{_DAYS})"
    rf"|next (?:week|lecture|time|class|session|term)|end of (?:the )?(?:day|week|month|term)"
    rf"|noon|midday|midnight|o'clock|(?:{_NUMS})(?::\d{{2}})? ?(?:am|pm|a\.m\.|p\.m\.)"
    rf"|(?:{_MONTHS})|\d{{1,2}}(?:st|nd|rd|th)|by (?:{_NUMS})\b)", re.I)

# Still to come, as opposed to already done.
_FUTURE = re.compile(
    r"\b(has to|have to|must|needs? to|is due|are due|due (?:on|by|at|in)|deadline|please|don't forget"
    r"|remember to|make sure|will be|should|for next)\b", re.I)
_PAST = re.compile(r"\b(handed in|already|was due|were due|thanks to everyone who|you did|you all did)\b", re.I)

# Exercises done in the room, not work for later.
_IN_CLASS = re.compile(
    r"\b(right now|take (?:\w+ )?(?:minutes?|mins?)|(?:have|give it) a go|in pairs|in groups"
    r"|with (?:your|the person next to you|a) neighbou?r|try (?:it|this|that) now|on your own now"
    r"|we'll go through it|before we go through|i'll give you (?:\w+ )?minutes?|discuss with"
    r"|let's (?:try|do) (?:it|this|one|that) together|pause (?:here|the))\b", re.I)

# A definition is being given.
_DEFINES = re.compile(
    r"\b((?:is|are) (?:a|an|the|what|when|where|how|any)\b|is defined|are defined|means\b|mean by"
    r"|(?:is|are) called|we call|refers? to|stands? for|known as|definition|says that"
    r"|(?:is|are) (?:basically|simply|just) )", re.I)

# Words a lecture uses that are not the subject; never worth a definition.
EVERYDAY = frozenset("""
lecture module course lab labs report reports deadline homework exam exams test slide slides message messages
letter letters word words alphabet student students teacher lecturer class book textbook chapter page pages friend
neighbour neighbor example examples question questions answer answers minute minutes today week notes people
time idea ideas problem problems thing things board screen projector coursework assignment reading term
""".split())

# A question left open.
_OPEN = re.compile(
    r"\b(think about|next (?:week|time|lecture)|open question|nobody knows|no one knows|still (?:argue|debate"
    r"|unknown|open|unsolved|don't)|we don't (?:really )?know|ever know|unsolved|won't answer|not going to answer"
    r"|leave (?:you|that|it) with|for you to (?:think|consider)|come back to|homework)\b", re.I)
# The next line starts answering it.
_ANSWER = re.compile(
    rf"^\W*(because|well\b|so\b|it's|it is|that's|the answer|simple|simply|yes\b|no\b|yeah\b|nope\b"
    rf"|(?:{_NUMS}|twenty|thirty|forty|fifty|hundred)\b)", re.I)

# Talk about the room, not the subject: "can everyone hear me?", "any questions?"
_ROOM = re.compile(
    r"\b(hear me|see the (?:slide|screen|board)|any questions|is that (?:clear|ok|okay|making sense|all right)"
    r"|everyone (?:ok|okay|happy|here)|who wants to|can you all|making sense so far|ready to (?:start|go))\b", re.I)

# What a model writes when there is nothing to list.
_NOTHING = re.compile(r"^\W*(none|n/?a|nothing|no (?:actions?|questions?|definitions?|deadlines?)"
                      r"(?: (?:were |was )?(?:given|set|mentioned|asked))?|not applicable|empty|-+)\W*$", re.I)

LEFT_OUT = "(a personal introduction, left out)"


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9']+", text.lower()) if len(w) > 3}


def is_introduction(text: str) -> bool:
    return bool(_INTRO.search(text))


def redact(text: str) -> str:
    """The line as the model sees it: introductions are left out."""
    return LEFT_OUT if is_introduction(text) else text


def is_deadline(text: str) -> bool:
    """A line that sets work still to do, with a time attached."""
    if not (_WORK.search(text) and _WHEN.search(text)):
        return False
    if _PAST.search(text) and not _FUTURE.search(text):
        return False
    return not (_IN_CLASS.search(text) and not _FUTURE.search(text))


def due_phrase(text: str) -> str:
    """'by five o'clock today', 'noon on Friday the ninth of January', 'next week'."""
    for pattern in (r"\bdeadline is ([^.;]+)", r"\bdue (?:on |by |at |in )?([^.;,]+)",
                    r"\b(by [^.;]+)", r"\b(before [^.;,]+)", r"\b(for next \w+)"):
        m = re.search(pattern, text, re.I)
        if m and _WHEN.search(m.group(1)):
            phrase = re.split(r",| so | otherwise | and (?!the )", m.group(1), maxsplit=1)[0].strip()
            if phrase.split()[0].lower() in ("for", "by", "before"):
                phrase = phrase[0].lower() + phrase[1:]
            return phrase[:60]
    return ", ".join(dict.fromkeys(m.group(0) for m in _WHEN.finditer(text)))[:60]


_TASK = re.compile(
    r"\b(read|write|finish|complete|practi[cs]e|revise|review|watch|bring|sign|submit|prepare|install"
    r"|download|email|register|book|print|upload|attempt|solve|answer the|work through|look (?:at|over|up))\b", re.I)


def is_task(text: str) -> bool:
    """Words that set a student work: read, write, submit, sign up, revise…"""
    return bool(_WORK.search(text) or _TASK.search(text))


def is_in_class(text: str) -> bool:
    """An exercise done in the lecture itself."""
    return bool(_IN_CLASS.search(text)) and not (_FUTURE.search(text) and _WHEN.search(text))


def is_past_work(text: str) -> bool:
    return bool(_PAST.search(text)) and not _FUTURE.search(text)


def is_everyday(term: str) -> bool:
    w = re.findall(r"[a-z']+", term.lower())
    return not w or all(x in EVERYDAY or len(x) <= 2 for x in w)


def is_defined_in(term: str, texts: list[str]) -> bool:
    """True when one of the lines names the term and defines something."""
    need = _words(term) or set(re.findall(r"[a-z0-9']+", term.lower()))
    for t in texts:
        if need <= set(re.findall(r"[a-z0-9']+", t.lower())) and _DEFINES.search(t):
            return True
    return False


def is_nothing(text: str) -> bool:
    """'None', 'N/A', 'No actions were given'."""
    return bool(_NOTHING.match(text))


def is_room_talk(text: str) -> bool:
    """A question about the room or the class, not the subject."""
    return bool(_ROOM.search(text))


def question_left_open(question: str, after: list[str]) -> bool:
    """False when the lecture answers the question straight away: later on the
    same line ("How do we fix this? We stop…") or in the next line or two."""
    if _OPEN.search(question) or any(_OPEN.search(t) for t in after[:1]):
        return True
    if is_room_talk(question):
        return False
    rest = question.rsplit("?", 1)[1].strip() if "?" in question else ""
    if len(rest.split()) >= 4:
        return False
    return not any(_ANSWER.search(t) for t in after[:2])
