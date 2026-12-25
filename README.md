# StackLoop — the three-function self-improvement loop

James's architecture (2026-12-25), verbatim in intent: *"make an internal
function outputting everything you do, then another function reading that
function, then another function optimizing where you make mistakes."*

Three functions, each reading only the previous function's output:

## Function 1 — EMIT (`emit.py`)

The single output channel for everything the stack does. Appends one JSON
object per line to `telemetry.jsonl`:

```json
{"ts": "...", "source": "...", "kind": "...", "summary": "...", "detail": "...", "outcome": "..."}
```

Kinds: `task`, `patch`, `test`, `failure`, `gate`, `run`, `note`.
Outcomes: `ok`, `fail`, `blocked`.

```sh
emit.py failure "Login looped twice" --source browser --outcome fail --detail "door not verified first"
emit.py ingest   # backfill from existing records (idempotent)
```

Ingest backfills from the records the stack already keeps —
`~/workspace/lessons-learned.md` (dated entries → failure/note events),
`~/workspace/watchtower/audit.log` (lines → run/gate events), and
`~/workspace/toolchain/STATUS.md` (section headers → milestone notes) —
tracking per-source file hashes, consumed byte offsets, and entry hashes
in `state.json`, so re-running ingest never duplicates an event.

## Function 2 — ANALYZE (`analyze.py`)

Reads **only** `telemetry.jsonl` and writes `findings.md` + `findings.json`:
mistake patterns ranked by cost — repeated failure signatures (a keyword
shared by ≥2 failure events), failure rate by source, blocked events, test
failures, gate events, and time-clustered failures. Every finding cites the
telemetry line numbers it rests on. A pattern appears only if the events
exist; nothing is invented.

## Function 3 — OPTIMIZE (`optimize.py`)

Reads `findings.json` and writes `fix-queue.md`: one concrete fix task per
ranked finding (top 5), in the exact format the self-patch loop consumes —
target project, defect, acceptance test, evidence lines. OPTIMIZE proposes;
it never patches.

## The loop

```
EMIT ──► telemetry.jsonl ──► ANALYZE ──► findings ──► OPTIMIZE ──► fix-queue
  ▲                                                                    │
  │                                                                    ▼
  └──── outcome recorded ◄── test-gated SELF-PATCH LOOP applies one fix,
                             keeps it only if the full test suite passes,
                             reverts + logs the failure otherwise
```

The loop runs on the stack's own harness: all three functions are
registered as Watchtower tools (`tools.d/` in `~/workspace/watchtower`),
and the self-patch loop (cron, every 4h) works the fix queue top-down.
Human gates are untouched: the loop patches only our own code, locally,
and anything external still waits for James's final review.

Python 3, stdlib only, written from scratch. MIT — © James Marcus Anderson.
