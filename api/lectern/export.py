"""Markdown export of a session: the summary (if there is one) and the transcript.

Transcript and model text are escaped, so a stray `#`, `*`, `<` or `[link](…)`
in speech or in a model's reply cannot become headings, HTML or links when the
file is rendered."""

from __future__ import annotations

import json
import re
from datetime import datetime

# Characters that change Markdown anywhere in a line. Parentheses need no
# escaping once brackets are escaped (no link can form).
_SPECIAL = re.compile(r"([\\`*_\[\]<>#|~])")
# At the start of a line these would start a list ("- x") or a numbered list ("1. x").
_BULLET = re.compile(r"^([-+])(\s)")
_NUMBER = re.compile(r"^(\d+)([.)])(\s)")


def md(text: str) -> str:
    out = _SPECIAL.sub(r"\\\1", " ".join(str(text).split()))
    out = _BULLET.sub(r"\\\1\2", out)
    return _NUMBER.sub(r"\1\\\2\3", out)


def clock(ms: int) -> str:
    s = max(0, int(ms) // 1000)
    return f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"


def _date(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).strftime("%d %B %Y, %H:%M UTC")
    except ValueError:
        return iso


def to_markdown(session: dict, segments: list[dict], summary: dict | None,
                include_summary: bool = True, include_transcript: bool = True) -> str:
    out = [f"# {md(session['title'])}", ""]
    duration = max((s["end_ms"] for s in segments), default=0)
    out += [f"Recorded {_date(session['created_at'])} · {clock(duration)} of transcript", ""]

    if include_summary and summary and summary.get("result"):
        r = json.loads(summary["result"])
        out += ["## Summary", "", md(r.get("summary", "")), ""]
        if r.get("note"):
            out += [f"*{md(r['note'])}*", ""]
        sections = (
            ("Key points", r.get("key_points", []), lambda i: md(i["text"])),
            ("Definitions", r.get("definitions", []), lambda i: f"**{md(i['term'])}**: {md(i['definition'])}"),
            ("Actions and deadlines", r.get("actions", []),
             lambda i: md(i["text"]) + (f" (due: {md(i['due'])})" if i.get("due") else "")),
            ("Open questions", r.get("questions", []), lambda i: md(i["text"])),
        )
        for heading, items, render in sections:
            out += [f"### {heading}", ""]
            out += [f"- `{clock(i['ts_ms'])}` {render(i)}" for i in items] or ["None noted."]
            out.append("")
        out += [f"*Summary written by {md(summary['model'])}. It may contain mistakes: "
                "check it against the transcript.*", ""]

    if include_transcript:
        out += ["## Transcript", ""]
        if not segments:
            out += ["No transcript yet.", ""]
        for s in segments:
            out += [f"`{clock(s['start_ms'])}` {md(s['text'])}", ""]
    return "\n".join(out).rstrip() + "\n"
