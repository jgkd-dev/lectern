"""Summarise the made-up two-hour lecture (tests/fake_lecture.py) with a real
model through lectern's own summariser, and score the result.

    python scripts/bench_summary.py --url http://127.0.0.1:11434/v1 --model llama3.2:3b --out result.json

Prints how long it took and what the summary got right and wrong. Nothing here
uses a real lecture.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

import fake_lecture  # noqa: E402

from lectern.config import Settings  # noqa: E402
from lectern.main import create_app  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", required=True)
    ap.add_argument("--model", required=True)
    ap.add_argument("--out", type=Path)
    args = ap.parse_args()

    lines = fake_lecture.build()
    with tempfile.TemporaryDirectory() as tmp:
        settings = Settings(data_dir=Path(tmp), start_worker=False, start_summariser=False,
                            llm_base_url=args.url.rstrip("/"), llm_model=args.model,
                            llm_auto_pull=False, llm_timeout_s=900)
        app = create_app(settings, transcriber=None)
        db = app.state.db
        sid = db.create_session("Introduction to Cryptography, lecture 1", False)["id"]
        chunk = db.add_chunk(sid, 0, 0, lines[-1][0] + 10_000, "/none")
        ends = [ms for ms, _ in lines[1:]] + [lines[-1][0] + 5000]
        db.complete_chunk(chunk["id"], [(ms, end, t) for (ms, t), end in zip(lines, ends)], 1)
        db.create_summary(sid, args.model, settings.llm_base_url, False, db.max_segment_id(sid))
        job = db.claim_next_summary()
        started = time.monotonic()
        app.state.summariser.run_job(job)
        elapsed = time.monotonic() - started
        done = db.get_summary(job["id"])
    if done["status"] != "done":
        print(f"{args.model}: failed after {elapsed:.0f}s: {done['error']}")
        return 1
    result = json.loads(done["result"])
    report = fake_lecture.score(result, lines)
    report.update(model=args.model, seconds=round(elapsed), sections=done["sections_total"])
    if args.out:
        args.out.write_text(json.dumps({"report": report, "result": result}, indent=2))
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
