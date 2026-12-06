#!/usr/bin/env python3
"""Score clear style signals without retaining any prompt or reply text."""
from __future__ import annotations

import json
import os
import re
import stat
import sys
import tempfile
import time
from pathlib import Path

GEMINI_HOME = Path(os.environ.get("GEMINI_HOME") or (Path.home() / ".gemini"))
ROOT = GEMINI_HOME / "hooks" / "reply-standard"
PENDING = ROOT / "pending.json"
MAX_EVENT_BYTES = 2 * 1024 * 1024
WORD = re.compile(r"\b[\w]+(?:['’][\w]+)?\b", re.UNICODE)
OPENING = re.compile(
    r"^(?:sure|certainly|great question|good question|thanks for asking|"
    r"happy to help|let me(?: take a look| help| explain)|"
    r"here(?:'s| is) (?:a quick )?(?:look|breakdown))\b",
    re.IGNORECASE,
)
CLOSING = re.compile(
    r"\b(?:hope this helps|happy to help|feel free to ask|"
    r"let me know if you need anything else)\.?\s*$",
    re.IGNORECASE,
)
LABELS = {
    "long_sentence": "long sentence",
    "opening_filler": "opening filler",
    "closing_filler": "closing filler",
    "em_dash": "em dash",
}


def read_event() -> dict | None:
    raw = sys.stdin.buffer.read(MAX_EVENT_BYTES + 1)
    if len(raw) > MAX_EVENT_BYTES:
        return None
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def strip_markup(text: str) -> str:
    text = re.sub(r"\x60\x60\x60[\s\S]*?(?:\x60\x60\x60|$)", " ", text)
    text = re.sub(r"\x60[^\x60\n]*\x60", " ", text)
    text = re.sub(r"^\s*>.*$", " ", text, flags=re.MULTILINE)
    return text


def score(text: str) -> dict:
    prose = strip_markup(text)
    lines = [line.strip() for line in prose.splitlines() if line.strip()]
    first = lines[0] if lines else ""
    last = lines[-1] if lines else ""
    first = re.sub(r"^(?:[-*+]\s+|\d+[.)]\s+)", "", first)
    last = re.sub(r"^(?:[-*+]\s+|\d+[.)]\s+)", "", last)
    sentences = [
        part.strip()
        for part in re.split(r"(?<=[.!?])\s+|\n+", prose)
        if len(WORD.findall(part)) >= 3
    ]
    lengths = [len(WORD.findall(sentence)) for sentence in sentences]
    signals = {}
    long_count = sum(length > 35 for length in lengths)
    if long_count:
        signals["long_sentence"] = long_count
    if OPENING.search(first):
        signals["opening_filler"] = 1
    if CLOSING.search(last):
        signals["closing_filler"] = 1
    em_dash_count = prose.count("\N{EM DASH}")
    if em_dash_count:
        signals["em_dash"] = em_dash_count
    return {
        "words": len(WORD.findall(prose)),
        "longest_sentence_words": max(lengths, default=0),
        "signals": signals,
    }


def write_pending(result: dict) -> None:
    ROOT.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(ROOT, 0o700)
    state = {
        "created_at": int(time.time()),
        "words": result["words"],
        "longest_sentence_words": result["longest_sentence_words"],
        "signals": result["signals"],
    }
    fd, temporary = tempfile.mkstemp(prefix=".pending-", dir=ROOT)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            os.fchmod(stream.fileno(), 0o600)
            json.dump(state, stream, separators=(",", ":"))
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, PENDING)
        os.chmod(PENDING, 0o600)
    finally:
        try:
            os.unlink(temporary)
        except OSError:
            pass


def clear_pending() -> None:
    try:
        info = PENDING.lstat()
        if stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode):
            PENDING.unlink()
    except OSError:
        pass


def main() -> int:
    try:
        event = read_event()
        if not event:
            return 0
        message = event.get("last_assistant_message")
        if not isinstance(message, str) or not message.strip():
            return 0
        result = score(message)
        if result["signals"]:
            write_pending(result)
        else:
            clear_pending()
    except Exception:
        clear_pending()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
