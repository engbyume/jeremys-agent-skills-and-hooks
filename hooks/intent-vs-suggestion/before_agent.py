#!/usr/bin/env python3
"""BeforeAgent hook: distinguish hard Instructions from rough Suggestions."""
from __future__ import annotations

import json
import re
import sys

SUGGESTION_RE = re.compile(
    r"\b("
    r"i guess|maybe|if you want|just some suggestions?|let's say|say if|"
    r"type thing|something like|or whatever|probably|not sure|"
    r"could we|what if|i think that'd be|for example"
    r")\b",
    re.IGNORECASE,
)

BASE_CONTEXT = (
    "Instruction vs. Suggestion Gate: Classify every part of the prompt before acting. "
    "(1) Hard Instruction -> execute as specified and harden/improve where helpful. "
    "(2) Suggestion / Rough Idea / Example -> do NOT implement literal mechanics blindly; "
    "identify the underlying goal/basis, check if the suggested approach actually works "
    "(platform limits, ToS, physics), and implement the best engineering solution for that goal."
)


def main() -> int:
    prompt = ""
    try:
        raw = sys.stdin.read()
        if raw.strip():
            data = json.loads(raw)
            prompt = str(data.get("prompt") or data.get("user_prompt") or "")
    except Exception:
        pass

    ctx = BASE_CONTEXT
    if prompt and SUGGESTION_RE.search(prompt):
        ctx = (
            "SUGGESTION CUES DETECTED IN PROMPT - " + BASE_CONTEXT
        )

    out = {
        "hookSpecificOutput": {
            "hookEventName": "BeforeAgent",
            "additionalContext": ctx,
        }
    }
    sys.stdout.write(json.dumps(out) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
