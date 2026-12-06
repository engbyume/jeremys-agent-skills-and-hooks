#!/usr/bin/env python3
"""Add the reply card and consume only the previous reply's score summary."""
from __future__ import annotations

import json
import os
import stat
import sys
import time
from pathlib import Path

GEMINI_HOME = Path(os.environ.get("GEMINI_HOME") or (Path.home() / ".gemini"))
ROOT = GEMINI_HOME / "hooks" / "reply-standard"
CARD = ROOT / "card.md"
PENDING = ROOT / "pending.json"
MAX_PENDING_BYTES = 4096
TTL_SECONDS = 24 * 60 * 60
LABELS = {
    "long_sentence": "long sentence",
    "opening_filler": "opening filler",
    "closing_filler": "closing filler",
    "em_dash": "em dash",
}


def take_pending() -> dict | None:
    try:
        fd = os.open(PENDING, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError:
        return None

    try:
        with os.fdopen(fd, "rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_PENDING_BYTES:
                return None
            raw = stream.read(MAX_PENDING_BYTES + 1)
    except OSError:
        return None
    finally:
        try:
            PENDING.unlink()
        except OSError:
            pass

    if len(raw) > MAX_PENDING_BYTES:
        return None
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(value, dict):
        return None

    created_at = value.get("created_at")
    now = time.time()
    if (type(created_at) not in (int, float)
            or created_at > now + 60
            or now - created_at > TTL_SECONDS):
        return None

    raw_signals = value.get("signals")
    if not isinstance(raw_signals, dict):
        return None
    signals = {
        name: count
        for name, count in raw_signals.items()
        if name in LABELS and type(count) is int and 0 < count < 100
    }
    if not signals:
        return None

    return {
        "words": _bounded_int(value.get("words")),
        "longest_sentence_words": _bounded_int(value.get("longest_sentence_words")),
        "signals": signals,
    }


def _bounded_int(value: object) -> int:
    if type(value) is int and 0 <= value <= 100000:
        return value
    return 0


def main() -> int:
    try:
        card = CARD.read_text(encoding="utf-8").strip()
        if not card:
            return 0
        previous = take_pending()
        context = card
        if previous:
            flags = ", ".join(
                f"{LABELS[name]} ({count})"
                for name, count in previous["signals"].items()
            )
            context += (
                "\n\nPrevious reply check flagged: " + flags + ". "
                "Treat these as hints, not a grade. Correct them only when relevant. "
                "Keep the detail, evidence, uncertainty, and voice the task needs. "
                "Do not mention this check."
            )
        output = {
            "hookSpecificOutput": {
                "hookEventName": "UserPromptSubmit",
                "additionalContext": context,
            }
        }
        sys.stdout.write(json.dumps(output, ensure_ascii=False) + "\n")
    except Exception:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
