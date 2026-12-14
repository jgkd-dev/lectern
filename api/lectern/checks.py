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
# "May" and "March" are months only as dates ("in May", "3 March"), not "you may", "march on".
_MONTHS = ("january|february|april|june|july|august|september|october|november|december"
           r"|(?:(?:in|by|on|before|until|of|early|late|mid|end of)\s+(?-i:May|March))"
           r"|(?-i:May|March)\s+\d{1,2}|\d{1,2}(?:st|nd|rd|th)?\s+(?:of\s+)?(?-i:May|March)")
_NUMS = r"\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve"

# "my name is", "I live in", "I work part-time at", "I'm twenty-four"
_INTRO = re.compile(
    r"\b(my name is|my name's|i'm called|call me|years old|i live in|i'm from|i am from|i come from"
    r"|i work (?:part[- ]time |full[- ]time )?(?:at|for|in)|i'm studying|i'm doing (?:a|an|this|the)"
    r"|i'm (?:twenty|thirty|forty|eighteen|nineteen|\d{2})\b|a bit about (?:me|myself)|about myself|my background"
    r"|introduce (?:myself|yourselves|yourself|ourselves|each other)|i did my (?:phd|masters|master's|degree|undergrad)"
    r"|i've been (?:teaching|working|here|at)|my colleague|i'm originally|(?:first|second|third|final)[- ]year student"
    r"|i'm (?-i:[A-Z][a-z]+)(?=,| and| by the way))", re.I)

# Something to do: hand-ins, reading, sign-ups, exams.
_WORK = re.compile(
    r"\b(due|deadline|hand (?:it |them |this )?in|submit|submission|(?:has|have|must|needs?) to be in"
    r"|sign up|register|read (?:chapter|section|pages?|the|up)|reading|homework|coursework|assignment"
    r"|report|essay|worksheet|problem sheet|quiz|presentation|prepare|exam|upload)\b", re.I)

# When: today, by five o'clock, next week, Friday the ninth of January…
_WHEN = re.compile(
    rf"\b(today|tonight|this (?:morning|afternoon|evening|week)|tomorrow|(?:{_DAYS})"
    rf"|next (?:week|lecture|time|class|session|term)|end of (?:the )?(?:day|week|month|term)"
    rf"|noon|midday|midnight|o'clock|(?:{_NUMS})(?::\d{{2}})? ?(?:am|pm|a\.m\.|p\.m\.)"
    rf"|(?:{_MONTHS})|\d{{1,2}}(?:st|nd|rd|th)|by (?:{_NUMS}))\b", re.I)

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
    r"|let's (?:try|do) (?:it|this|one|that) together|pause (?:here|the)|we'll discuss|let's discuss"
    r"|we'll go through|(?:you've got|you have|we'll give you|i'll give you|in the next|within)\s+(?:\w+\s+)?"
    r"(?:minutes?|mins?|seconds?)|(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten|fifteen|twenty|thirty)"
    r"\s+(?:more\s+)?(?:minutes?|mins?|seconds?))\b", re.I)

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

# A summary item about introductions ("the lecturer introduces themselves").
_ABOUT_INTRO = re.compile(
    r"\bintroduc\w*\s+(?:\w+\s+){0,3}?(?:themselves|himself|herself|myself|yourselves|ourselves|each other"
    r"|(?:their |his |her |the )?colleagues?|the team|the students|the lecturers?)\b|\bintroductions\b"
    r"|\bgot to know\b|\bself-introduc", re.I)

# Words that turn what follows around: "not for Monday", "isn't due Friday".
_NEGATION = re.compile(r"\b(not|n't|never|no)\b", re.I)

# The lecturer's own task: "I'll provide feedback", "I will post the slides".
_LECTURER = re.compile(r"\b(?:i'll|i will|i'm going to|i am going to)\s+(?:also\s+)?((?:[\w']+\s*){1,6})", re.I)

# A time of day, as opposed to a date.
_CLOCK = re.compile(r"o'clock|noon|midday|midnight|\d(?:am|pm)\b|\d:\d\d", re.I)

_WORDNUM = {w: str(i) for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen twenty".split())}
_ORDINAL = {w: str(i) for i, w in enumerate(
    "zeroth first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth "
    "fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth twentieth".split())}
_ORDINAL.update({"twenty-first": "21", "twenty-second": "22", "twenty-third": "23", "twenty-fourth": "24",
                 "twenty-fifth": "25", "twenty-sixth": "26", "twenty-seventh": "27", "twenty-eighth": "28",
                 "twenty-ninth": "29", "thirtieth": "30", "thirty-first": "31"})

LEFT_OUT = "(a personal introduction, left out)"


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9']+", text.lower()) if len(w) > 3}


def is_introduction(text: str) -> bool:
    return bool(_INTRO.search(text))


def redact(text: str) -> str:
    """The line as the model sees it: introductions are left out."""
    return LEFT_OUT if is_introduction(text) else text


def is_question(text: str) -> bool:
    """'Do you want us to write it before Monday?' (but not 'It's due Friday, OK?')."""
    t = text.strip()
    return t.endswith("?") and bool(re.match(
        r"^\W*(?:so,?\s+|and\s+|but\s+)?(?:do|does|did|can|could|should|shall|will|would|is|are|was|were|when"
        r"|what|how|why|where|who|which|have|has)\b", t, re.I))


def about_introductions(text: str) -> bool:
    """A summary item or sentence about people introducing themselves."""
    return bool(_ABOUT_INTRO.search(text))


def drop_intro_sentences(text: str) -> str:
    """A summary paragraph without its sentences about introductions."""
    parts = re.split(r"(?<=[.!?])\s+", text.strip())
    return " ".join(p for p in parts if p and not about_introductions(p))


def is_deadline(text: str) -> bool:
    """A line that sets work still to do, with a time attached."""
    if is_question(text):
        return False  # a question about work sets nothing; its answer may (see answer_sets_work)
    if not (_WORK.search(text) and _WHEN.search(text)):
        return False
    if _PAST.search(text) and not _FUTURE.search(text):
        return False
    return not (_IN_CLASS.search(text) and not _FUTURE.search(text))


def _plain_times(text: str) -> str:
    """'3 p.m.' -> '3pm', so a full stop inside a time doesn't end the phrase."""
    return re.sub(r"\b(\d{1,2}(?::\d{2})?)\s*([ap])\.?m\.?(?=\W|$)", r"\1\2m", text, flags=re.I)


def _negated(text: str, start: int) -> bool:
    """True when one of the three words before `start` is a negation."""
    before = re.findall(r"[\w']+", text[:start])[-3:]
    return any(_NEGATION.fullmatch(w) or w.lower().endswith("n't") for w in before)


def due_phrase(text: str) -> str:
    """The deadline as said: 'by five o'clock today', 'noon on Friday the ninth of
    January', 'for next week', 'not before Sunday 6pm'. A negated time ("not for
    Monday") is never given as the due date. When the phrase has only a date or
    only a time and the line gives the other elsewhere ("a certain date in
    January, by 3pm"), the two are joined."""
    text = _plain_times(text)
    for pattern in (r"\bdeadline is ([^.;]+)", r"\bdue (?:on |by |at |in )?([^.;,]+)",
                    r"\b(by [^.;]+)", r"\b(before [^.;,]+)", r"\b(for next \w+)"):
        for m in re.finditer(pattern, text, re.I):
            if not _WHEN.search(m.group(1)):
                continue
            phrase = re.split(r",| so | otherwise | and (?!the )", m.group(1), maxsplit=1)[0].strip()
            if phrase.split()[0].lower() in ("for", "by", "before"):
                phrase = phrase[0].lower() + phrase[1:]
            if _negated(text, m.start()):
                if phrase.split()[0].lower() != "before":
                    continue  # "not for Monday": not the due date
                return ("not " + phrase)[:60]  # "not before Sunday 6pm": the earliest time; keep the "not"
            has_clock = bool(_CLOCK.search(phrase))
            has_date = any(not _CLOCK.fullmatch(w.group(0)) for w in _WHEN.finditer(phrase))
            if has_clock != has_date:  # only one half: look for the other half on the line
                for w in _WHEN.finditer(text):
                    if w.group(0).lower() in phrase.lower() or _negated(text, w.start()):
                        continue
                    if bool(_CLOCK.fullmatch(w.group(0))) == has_clock:
                        continue
                    if w.start() < m.start():
                        phrase = f"{w.group(0)}, {phrase}"
                    else:
                        lead = re.search(r"\b(by|at|before)\s+$", text[:w.start()], re.I)
                        phrase = f"{phrase}, {lead.group(1).lower() + ' ' if lead else ''}{w.group(0)}"
                    break
            return phrase[:60]
    found = [m.group(0) for m in _WHEN.finditer(text) if not _negated(text, m.start())]
    return ", ".join(dict.fromkeys(found))[:60]


def _specifics(text: str) -> list[str]:
    """The parts of a date that pin it down: days, months, dates, times."""
    t = _plain_times(text).lower()
    out = []
    for m in re.finditer(r"[a-z0-9'-]+", t):
        w = m.group(0)
        if w in _ORDINAL:
            out.append(_ORDINAL[w] + "#")
        elif re.fullmatch(r"\d{1,2}(?:st|nd|rd|th)", w):
            out.append(re.sub(r"\D", "", w) + "#")
        elif re.fullmatch(r"\d{1,2}(?::\d{2})?(?:am|pm)", w):
            out.append(w)
        elif w in _DAYS.split("|") or w in ("january february march april may june july august september october "
                                            "november december today tonight tomorrow noon midday midnight").split():
            out.append(w)
        elif w in ("week", "month", "term", "day", "lecture") and re.search(rf"\b(?:next|this|end of the|of the) {w}", t):
            out.append(w)
    return out


def due_supported(due: str, line: str) -> bool:
    """True when every part of the due date that pins it down (day, date, month,
    time) was said on the line, and not as "not …". A due date with nothing
    specific in it ("soon") is not supported."""
    want = _specifics(due)
    if not want:
        return False
    plain = _plain_times(line)
    low = plain.lower()
    have: dict[str, bool] = {}
    for m in re.finditer(r"[a-z0-9'-]+", low):
        w = m.group(0)
        found = _specifics(w) or ([_WORDNUM[w]] if w in _WORDNUM else [])
        if re.search(r"\b(?:next|this|end of the|of the) " + re.escape(w) + r"\b", low):
            found = found + [w]
        for sp in found:
            have[sp] = have.get(sp, False) or not _negated(plain, m.start())
    says_not = bool(_NEGATION.search(due))
    return all(sp in have and (have[sp] or says_not) for sp in want)


def is_lecturer_task(item: str, line: str) -> bool:
    """'Provide feedback' from "I'll give you feedback tomorrow": the lecturer's
    job. True when the item shares its verb, or a real word, with what the
    lecturer said they will do."""
    said = _words(item) | set(re.findall(r"[a-z']+", item.lower())[:1])
    for m in _LECTURER.finditer(line):
        will = re.findall(r"[a-z']+", m.group(1).lower())
        if will and (will[0] in said or {w for w in will if len(w) > 3} & said):
            return True
    return False


def answer_sets_work(question: str, answer: str) -> bool:
    """A question about work ("Do you want us to write the report before Monday?")
    answered with a time ("No, by the end of today")."""
    if not (is_question(question) and _WORK.search(question)):
        return False
    plain = _plain_times(answer)
    return any(not _negated(plain, m.start()) for m in _WHEN.finditer(plain))


def task_from_question(question: str) -> str:
    """'Do you want us to write the report before Monday and upload it?' ->
    'Write the report and upload it' (the times in a question may be wrong)."""
    t = re.sub(r"^\W*(?:so,?\s+)?(?:do|should|can|could|shall|will|would)\s+(?:you\s+want\s+)?(?:us|we|i)\s+"
               r"(?:to\s+|need\s+to\s+|have\s+to\s+)?", "", question.strip(), flags=re.I)
    t = re.sub(r"\s*\b(?:before|by|on|until|for)\s+(?:the\s+)?(?:[\w']+\s+)??(?:" + _DAYS
               + r"|today|tonight|tomorrow|next \w+|end of the \w+)\b", "", t, flags=re.I)
    t = t.rstrip("?. ").strip()
    return (t[:1].upper() + t[1:]) if t else question


_TASK = re.compile(
    r"\b(read|write|finish|complete|practi[cs]e|revise|review|watch|bring|sign|submit|prepare|install"
    r"|download|email|register|book|print|upload|attempt|solve|answer the|work through|look (?:at|over|up))\b", re.I)


def is_task(text: str) -> bool:
    """Words that set a student work: read, write, submit, sign up, revise…"""
    return bool(_WORK.search(text) or _TASK.search(text))


def sets_work(text: str) -> bool:
    """A task verb ("read chapter two"), or work with a requirement ("the
    assignment has to be in"). Mentioning an assignment is not enough."""
    return bool(_TASK.search(text) or (_WORK.search(text) and _FUTURE.search(text)))


def is_in_class(text: str) -> bool:
    """An exercise done in the lecture itself."""
    if not _IN_CLASS.search(text):
        return False
    plain = _plain_times(text)
    days = [m for m in _WHEN.finditer(plain) if not _negated(plain, m.start())]
    return not (_FUTURE.search(text) and days)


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


def _consonants(word: str) -> set[str]:
    import unicodedata
    plain = "".join(c for c in unicodedata.normalize("NFKD", word.lower()) if c.isalpha())
    return {c for c in plain if c not in "aeiouy"}


def respell(text: str, vocabulary: str) -> str:
    """Put the lecture's own spelling back where speech recognition misheard a
    named term: with "Vigenère cipher" in the vocabulary, "the Virginia cipher"
    becomes "the Vigenère cipher". Only multi-word terms, only a capitalised word
    followed by the rest of the term, starting with the same letter and with
    nearly the same consonants. Used on the text a model reads, never on the
    stored transcript."""
    terms = [" ".join(t.split()) for t in re.split(r"[,;\n]", vocabulary)]
    for term in terms:
        words = term.split()
        if len(words) < 2:
            continue
        right = words[0]
        pattern = r"\b(?-i:([A-Z][\w'’-]+))\s+" + r"\s+".join(re.escape(w) for w in words[1:]) + r"\b"

        def fix(m: re.Match) -> str:
            heard = m.group(1)
            if heard.lower() == right.lower() or heard[0].lower() != right[0].lower():
                return m.group(0)
            a, b = _consonants(heard), _consonants(right)
            if not a or not b or len(a & b) / len(a | b) < 0.6:
                return m.group(0)
            return term if m.group(0)[len(heard):].strip() == " ".join(words[1:]) else right + m.group(0)[len(heard):]

        text = re.sub(pattern, fix, text, flags=re.I)
    return text
