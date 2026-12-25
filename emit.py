#!/usr/bin/env python3
"""EMIT — Function 1 of the stack loop.

The single output channel for everything the stack does. Every event is
one JSON object appended to telemetry.jsonl:

    {ts, source, kind, summary, detail, outcome}

Kinds: task, patch, test, failure, gate, run, note.
Outcomes: ok, fail, blocked (or "" when not applicable).

Usage:
    emit.py <kind> <summary> [--source X] [--outcome ok|fail|blocked] [--detail "..."]
    emit.py ingest            backfill from existing records (idempotent)
    (no args)                 Watchtower mode: read one JSON request on stdin

Ingest sources:
    ~/workspace/lessons-learned.md   each dated entry -> failure (or note)
    ~/workspace/watchtower/audit.log each line -> run/gate event
    ~/workspace/toolchain/STATUS.md  each section header -> note

Idempotency: state.json records, per source, the file hash, the byte
offset already consumed (append-only logs), and the set of entry hashes
already emitted. Re-running ingest adds nothing twice.

Stdlib only. Written from scratch, 2026-12-25.
"""

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime
from pathlib import Path

BASE = Path(__file__).resolve().parent
TELEMETRY = BASE / "telemetry.jsonl"
STATE = BASE / "state.json"

LESSONS = Path.home() / "workspace" / "lessons-learned.md"
AUDIT_LOG = Path.home() / "workspace" / "watchtower" / "audit.log"
STATUS_MD = Path.home() / "workspace" / "toolchain" / "STATUS.md"

KINDS = ("task", "patch", "test", "failure", "gate", "run", "note")
OUTCOMES = ("ok", "fail", "blocked", "")


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def append_event(ev: dict) -> None:
    with TELEMETRY.open("a", encoding="utf-8") as f:
        f.write(json.dumps(ev, ensure_ascii=False) + "\n")


def make_event(kind, summary, source="stackloop", outcome="", detail="", ts=None):
    return {
        "ts": ts or now_iso(),
        "source": source,
        "kind": kind,
        "summary": summary,
        "detail": detail,
        "outcome": outcome,
    }


def load_state() -> dict:
    if STATE.exists():
        try:
            return json.loads(STATE.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
    return {}


def save_state(state: dict) -> None:
    STATE.write_text(json.dumps(state, indent=2, sort_keys=True), encoding="utf-8")


def file_hash(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


def entry_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


# ---------------------------------------------------------------- ingest

NON_FAILURE_MARKERS = (
    "STANDING RULE", "SYSTEM UPGRADE", "WEEKLY REVIEW", "PROOF", "CORRECTION",
)


def ingest_lessons(state: dict) -> int:
    if not LESSONS.exists():
        return 0
    src = state.setdefault("lessons", {"hash": "", "entries": []})
    seen = set(src.get("entries", []))
    text = LESSONS.read_text(encoding="utf-8", errors="replace")
    # Entries begin at "## YYYY-MM-DD ..." headers.
    parts = re.split(r"(?m)^(## .*)$", text)
    added = 0
    for i in range(1, len(parts), 2):
        header = parts[i].strip()
        body = parts[i + 1] if i + 1 < len(parts) else ""
        eh = entry_hash(header + body[:400])
        if eh in seen:
            continue
        seen.add(eh)
        m = re.match(r"## (\d{4}-\d{2}-\d{2})(?: ~?(\d{2}:\d{2}))?\s*(?:CST)?\s*—\s*(.*)", header)
        if m:
            date, time_, title = m.group(1), m.group(2) or "00:00", m.group(3).strip()
            ts = f"{date}T{time_}:00"
        else:
            title, ts = header.lstrip("# ").strip(), now_iso()
        root = ""
        rm = re.search(r"Root cause:\*\*\s*(.+)", body)
        if rm:
            root = rm.group(1).strip()
        is_note = any(k in title.upper() for k in NON_FAILURE_MARKERS)
        ev = make_event(
            "note" if is_note else "failure",
            title,
            source="lessons-learned",
            outcome="ok" if is_note else "fail",
            detail=root,
            ts=ts,
        )
        append_event(ev)
        added += 1
    src["entries"] = sorted(seen)
    src["hash"] = file_hash(LESSONS)
    return added


def ingest_audit_log(state: dict) -> int:
    if not AUDIT_LOG.exists():
        return 0
    src = state.setdefault("watchtower-audit", {"offset": 0})
    offset = int(src.get("offset", 0))
    data = AUDIT_LOG.read_bytes()
    if len(data) < offset:  # file was truncated/rotated; start over
        offset = 0
    new = data[offset:].decode("utf-8", errors="replace")
    added = 0
    for line in new.splitlines():
        line = line.strip()
        if not line:
            continue
        low = line.lower()
        kind = "gate" if ("gate" in low or "pending" in low or "approve" in low) else "run"
        if "fail" in low or "error" in low:
            outcome = "fail"
        elif "gate-block" in low or "blocked" in low or "pending" in low:
            outcome = "blocked"
        else:
            outcome = "ok"
        tm = re.match(r"\[?(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2})", line)
        ev = make_event(kind, line[:300], source="watchtower",
                        outcome=outcome, ts=tm.group(1) if tm else now_iso())
        append_event(ev)
        added += 1
    src["offset"] = len(data)
    return added


def ingest_status(state: dict) -> int:
    if not STATUS_MD.exists():
        return 0
    src = state.setdefault("toolchain-status", {"hash": "", "entries": []})
    seen = set(src.get("entries", []))
    added = 0
    for line in STATUS_MD.read_text(encoding="utf-8", errors="replace").splitlines():
        if re.match(r"^#{1,3}\s+\S", line):
            title = line.lstrip("#").strip()
            eh = entry_hash("status|" + title)
            if eh in seen:
                continue
            seen.add(eh)
            append_event(make_event("note", title, source="toolchain-status",
                                    outcome="ok"))
            added += 1
    src["entries"] = sorted(seen)
    src["hash"] = file_hash(STATUS_MD)
    return added


def do_ingest() -> dict:
    state = load_state()
    counts = {
        "lessons-learned": ingest_lessons(state),
        "watchtower-audit": ingest_audit_log(state),
        "toolchain-status": ingest_status(state),
    }
    save_state(state)
    return counts


# ------------------------------------------------------------------- CLI

def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)

    # Watchtower mode: no args, JSON request on stdin.
    if not argv:
        raw = sys.stdin.read().strip()
        if raw:
            try:
                req = json.loads(raw)
            except json.JSONDecodeError:
                req = {}
            ev = make_event(
                req.get("kind", "note") if req.get("kind", "note") in KINDS else "note",
                str(req.get("summary", "")),
                source=str(req.get("source", "watchtower")),
                outcome=str(req.get("outcome", "")),
                detail=str(req.get("detail", "")),
            )
            append_event(ev)
            print(json.dumps({"emitted": ev}))
            return 0
        print(__doc__)
        return 0

    if argv[0] == "ingest":
        counts = do_ingest()
        total = sum(counts.values())
        print(json.dumps({"ingested": counts, "total_new": total}))
        return 0

    ap = argparse.ArgumentParser(prog="emit.py")
    ap.add_argument("kind", choices=KINDS)
    ap.add_argument("summary")
    ap.add_argument("--source", default="stackloop")
    ap.add_argument("--outcome", default="", choices=OUTCOMES)
    ap.add_argument("--detail", default="")
    args = ap.parse_args(argv)
    ev = make_event(args.kind, args.summary, source=args.source,
                    outcome=args.outcome, detail=args.detail)
    append_event(ev)
    print(json.dumps({"emitted": ev}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
