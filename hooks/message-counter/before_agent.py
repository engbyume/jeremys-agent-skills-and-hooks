#!/usr/bin/env python3
"""Inject a lightweight 30-message counter & autonomous handoff reminder."""
import json
import sys

CONTEXT = (
    "30-Message Counter: Always display `Message X of 30` visibly in your response. "
    "Advance +1 for quick turns (<2m), +1..+2 for medium (5-15m), +3..+5 for heavy (15-30m), "
    "+8..+12 for 1h+ runs. At `Message 30 of 30` (unless the user says otherwise), "
    "autonomously output a compact, lossless handoff payload (Objective, Constraints, Progress, "
    "Evidence Paths, Next Action) to continue in a fresh chat in the same project."
)

def main() -> int:
    out = {
        "hookSpecificOutput": {
            "hookEventName": "BeforeAgent",
            "additionalContext": CONTEXT,
        }
    }
    sys.stdout.write(json.dumps(out) + "\n")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
