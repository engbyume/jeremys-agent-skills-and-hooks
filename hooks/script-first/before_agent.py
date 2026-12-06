#!/usr/bin/env python3
"""BeforeAgent hook: enforce Script-First with quality/speed guardrails and iteration."""
from __future__ import annotations

import json
import sys

CONTEXT = (
    "Script-First Gate (Every Prompt): Before and during execution, check whether any part "
    "of the task (file/DB/JSON/DOCX/ZIP parsing, batch edits, date math, log scanning, "
    "or multi-item verification) can be done with a Python (`python3`) or shell script instead "
    "of repeated agent tool calls (`read_file`, `edit_file`, `grep`, `repl`, MCP). "
    "Only use a script when it keeps >=90% effectiveness and >=70% speed (no slow/fragile overhead). "
    "Always monitor script output/exit codes, iterate/fix, and rerun until the desired verified output is reached."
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
