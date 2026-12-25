#!/usr/bin/env python3
"""OPTIMIZE — Function 3 of the stack loop.

Reads findings.json (the output of Function 2, analyze.py) and writes
fix-queue.md: one concrete fix task per ranked finding, top 5, in the
exact format the test-gated self-patch loop consumes:

    ## FIX-00N — <defect>
    - Target project: ...
    - Defect: ...
    - Acceptance test: ...
    - Evidence: telemetry lines ... (findings.md rank N)

OPTIMIZE proposes; it never patches. Patching stays with the self-patch
loop, which applies a fix only when the target project's full test suite
passes, and records the outcome back through EMIT — closing the loop.

Stdlib only. Written from scratch, 2026-12-25.
"""

import json
from pathlib import Path

BASE = Path(__file__).resolve().parent
FINDINGS_JSON = BASE / "findings.json"
FIX_QUEUE = BASE / "fix-queue.md"

# Keyword -> (target project, acceptance test template). Templates are
# filled from the finding itself; nothing here invents a defect.
PROJECT_MAP = [
    (("login", "sign-in", "signin", "lockout", "portal"),
     "account-access workflow (login gate)",
     "Re-run the affected sign-in flow once: correct door and username format verified before the first attempt, one secure card, zero lockouts, session confirmed live."),
    (("browser",),
     "browser-task workflow",
     "Re-run the affected browser task end-to-end in the cloud browser with all files granted at launch; it completes without a mid-run stall or a wrong-surface placement."),
    (("backup", "upload", "dropbox"),
     "~/workspace toolchain backup scripts",
     "Run the backup script end-to-end; verify the remote copy independently by listing/opening it and matching size + content hash against the local archive."),
    (("checklist", "truncat", "collector", "preservation"),
     "~/workspace/bareboard collection pipeline",
     "Re-run the collector write path on a copy of the live checklist: row count after write >= row count before, safewrite shrink-guard fires on a simulated truncation, hashes match."),
    (("rate", "429", "limit"),
     "agent orchestration (Bench dispatch)",
     "Dispatch the previously failing workload: a 429 death triggers checkpoint/resume instead of total loss; the run's output is recovered or the failure is logged with its checkpoint state."),
    (("refram", "paraphrase", "word"),
     "response discipline (literal-words protocol)",
     "Replay the original instruction verbatim: every operative word (only/unless/never/don't/except/if/until) is carried as a constraint in the executed work, verified by diff before delivery."),
    (("estimat", "figure", "number", "verifi"),
     "verification discipline (source-scoped claims)",
     "Re-derive the figure from the primary source document; the delivered number matches the source character-for-character with its scope and year stated."),
    (("submit", "application", "review"),
     "job-application pipeline",
     "Re-run the packet build: every field traces to the Answer Card, the complete item is presented for final review before any submit path is armed, evidence packet complete."),
]

DEFAULT_PROJECT = "vigil stack (process + tooling)"
DEFAULT_TEST = ("Re-run the workflow that produced the cited events; the same "
                "failure signature does not recur, and the run is recorded in telemetry via EMIT.")


def project_for(finding):
    text = (finding.get("title", "") + " " + finding.get("keyword", "")).lower()
    for keys, project, test in PROJECT_MAP:
        if any(k in text for k in keys):
            return project, test
    if finding["type"] == "failure_rate_by_source":
        return f"source '{finding.get('source', '?')}' (per findings)", DEFAULT_TEST
    if finding["type"] == "blocked_events":
        return "watchtower / gate workflow", (
            "Re-run the blocked task class: it either completes, or blocks with a named "
            "constraint and an approval path — never a silent stall.")
    if finding["type"] == "gate_events":
        return "watchtower (~/workspace/watchtower)", (
            "watchtower doctor passes and the gated demo task still cannot execute "
            "before its approval artifact exists (make test).")
    if finding["type"] == "test_failures":
        return "owning project's test suite", (
            "The cited failing test passes, and the full suite passes with it — no test weakened.")
    if finding["type"] == "time_clustered_failures":
        return "vigil stack (process + tooling)", DEFAULT_TEST
    return DEFAULT_PROJECT, DEFAULT_TEST


def main() -> int:
    if not FINDINGS_JSON.exists():
        print(json.dumps({"error": "findings.json missing — run analyze.py first"}))
        return 1
    data = json.loads(FINDINGS_JSON.read_text(encoding="utf-8"))
    findings = data.get("findings", [])[:5]

    out = [
        "# Fix Queue — from findings.json (Function 3: OPTIMIZE)",
        "",
        "Consumed by the test-gated self-patch loop, top-down. One fix per run.",
        "A fix ships only when its acceptance test passes; the outcome is recorded via EMIT.",
        "",
    ]
    for i, f in enumerate(findings, 1):
        project, test = project_for(f)
        ev = ", ".join(str(n) for n in f.get("lines", [])[:30])
        out += [
            f"## FIX-{i:03d} — {f['title']}",
            f"- Target project: {project}",
            f"- Defect: {f['title']} (finding type: {f['type']}, count: {f.get('count', f.get('cost_rank_basis', ''))})",
            f"- Acceptance test: {test}",
            f"- Evidence: telemetry lines {ev} (findings.md rank {f.get('rank', i)})",
            "",
        ]
    FIX_QUEUE.write_text("\n".join(out), encoding="utf-8")
    print(json.dumps({"fixes": len(findings),
                      "head": [f["title"] for f in findings[:3]]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
