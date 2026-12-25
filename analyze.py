#!/usr/bin/env python3
"""ANALYZE — Function 2 of the stack loop.

Reads ONLY telemetry.jsonl (the output of Function 1, emit.py) and writes
findings.md + findings.json: the stack's mistake patterns, ranked by cost.

Findings produced:
  - repeated failure signatures: content keywords shared by >= 2 failure
    events (each finding cites the telemetry line numbers it rests on)
  - failure rate by source
  - blocked events
  - test failures
  - gate events
  - time-clustered failures (dates carrying >= 3 failures)

No invention: a pattern appears only if the events exist. Every finding
carries its evidence line numbers.

Stdlib only. Written from scratch, 2026-12-25.
"""

import json
import re
from collections import Counter, defaultdict
from pathlib import Path

BASE = Path(__file__).resolve().parent
TELEMETRY = BASE / "telemetry.jsonl"
FINDINGS_JSON = BASE / "findings.json"
FINDINGS_MD = BASE / "findings.md"

STOPWORDS = {
    "the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "with",
    "was", "were", "is", "it", "its", "as", "at", "by", "from", "that",
    "this", "had", "has", "not", "no", "my", "his", "he", "i", "we",
    "failure", "root", "cause", "fix", "rule", "error", "errors",
    "instead", "before", "after", "when", "than", "then", "into",
    "about", "over", "under", "being", "been", "were", "what",
    # Boilerplate of the failure log's own format: the user's name, and
    # words carried by entry scaffolding ("at his order", "(OPEN)",
    # "browser task", "treated as") rather than by any defect.
    "james", "order", "task", "work", "open", "treated", "source",
    "caught", "presented",
}


def stem(word: str) -> str:
    w = word.lower()
    for suf in ("ing", "ed", "es", "s"):
        if w.endswith(suf) and len(w) - len(suf) >= 4:
            return w[: -len(suf)]
    return w


def keywords(text: str) -> set:
    words = re.findall(r"[a-z0-9][a-z0-9\-]{3,}", (text or "").lower())
    out = set()
    for w in words:
        if w in STOPWORDS:
            continue
        out.add(stem(w))
    return out


def load_events():
    events = []
    if not TELEMETRY.exists():
        return events
    for i, line in enumerate(TELEMETRY.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        ev["_line"] = i
        events.append(ev)
    return events


def build_findings(events):
    findings = []
    failures = [e for e in events if e.get("kind") == "failure" or e.get("outcome") == "fail"]
    fail_events = [e for e in events if e.get("kind") == "failure"]

    # --- repeated failure signatures (keyword shared by >= 2 failures)
    kw_lines = defaultdict(list)
    kw_forms = defaultdict(Counter)
    for e in fail_events:
        text = (e.get("summary", "") + " " + e.get("detail", ""))
        for w in re.findall(r"[a-z0-9][a-z0-9\-]{3,}", text.lower()):
            if w in STOPWORDS:
                continue
            kw_lines[stem(w)].append(e["_line"])
            kw_forms[stem(w)][w] += 1
    sigs = []
    for st, lines in kw_lines.items():
        uniq = sorted(set(lines))
        if len(uniq) >= 2:
            form = kw_forms[st].most_common(1)[0][0]
            sigs.append((len(uniq), form, uniq))
    sigs.sort(key=lambda t: (-t[0], t[2][0]))
    for count, form, lines in sigs:
        findings.append({
            "type": "repeated_failure_signature",
            "title": f"Failure signature '{form}' recurs in {count} failure events",
            "keyword": form,
            "count": count,
            "lines": lines,
            "cost_rank_basis": count,
        })

    # --- failure rate by source
    by_source_total = Counter(e.get("source", "?") for e in events)
    by_source_fail = Counter(e.get("source", "?") for e in failures)
    for src, total in by_source_total.most_common():
        f = by_source_fail.get(src, 0)
        if total:
            findings.append({
                "type": "failure_rate_by_source",
                "title": f"Source '{src}': {f}/{total} events are failures ({100.0 * f / total:.0f}%)",
                "source": src, "failures": f, "total": total,
                "lines": [e["_line"] for e in failures if e.get("source") == src][:50],
                "cost_rank_basis": f,
            })

    # --- blocked events
    blocked = [e for e in events if e.get("outcome") == "blocked"]
    if blocked:
        findings.append({
            "type": "blocked_events",
            "title": f"{len(blocked)} blocked events",
            "count": len(blocked),
            "lines": [e["_line"] for e in blocked],
            "cost_rank_basis": len(blocked),
        })

    # --- test failures
    test_fail = [e for e in events if e.get("kind") == "test" and e.get("outcome") == "fail"]
    if test_fail:
        findings.append({
            "type": "test_failures",
            "title": f"{len(test_fail)} test-failure events",
            "count": len(test_fail),
            "lines": [e["_line"] for e in test_fail],
            "cost_rank_basis": len(test_fail),
        })

    # --- gate events
    gates = [e for e in events if e.get("kind") == "gate"]
    if gates:
        findings.append({
            "type": "gate_events",
            "title": f"{len(gates)} gate events ({sum(1 for e in gates if e.get('outcome') == 'blocked')} blocked at gate)",
            "count": len(gates),
            "lines": [e["_line"] for e in gates],
            "cost_rank_basis": len(gates),
        })

    # --- time-clustered failures (same date, >= 3)
    by_date = defaultdict(list)
    for e in fail_events:
        d = (e.get("ts") or "")[:10]
        if d:
            by_date[d].append(e["_line"])
    for d, lines in sorted(by_date.items()):
        if len(lines) >= 3:
            findings.append({
                "type": "time_clustered_failures",
                "title": f"{len(lines)} failures clustered on {d}",
                "date": d, "count": len(lines),
                "lines": sorted(lines),
                "cost_rank_basis": len(lines),
            })

    # Rank: repeated signatures first (recurrence = compounding cost),
    # then everything by count.
    def rank_key(f):
        prio = 0 if f["type"] == "repeated_failure_signature" else 1
        return (prio, -f["cost_rank_basis"], f["lines"][0] if f["lines"] else 0)

    findings.sort(key=rank_key)
    for i, f in enumerate(findings, 1):
        f["rank"] = i
    return findings


def main() -> int:
    events = load_events()
    findings = build_findings(events)
    summary = {
        "telemetry_lines": len(events),
        "failures": sum(1 for e in events if e.get("kind") == "failure"),
        "findings": findings,
    }
    FINDINGS_JSON.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    lines = [
        "# Stack Findings — from telemetry.jsonl (Function 2: ANALYZE)",
        "",
        f"Events read: {summary['telemetry_lines']} · failure events: {summary['failures']} · findings: {len(findings)}",
        "",
    ]
    for f in findings:
        lines.append(f"## {f['rank']}. [{f['type']}] {f['title']}")
        lines.append(f"Evidence: telemetry lines {', '.join(str(n) for n in f['lines'][:30])}")
        lines.append("")
    FINDINGS_MD.write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({"events": len(events), "findings": len(findings),
                      "top": [f["title"] for f in findings[:3]]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
