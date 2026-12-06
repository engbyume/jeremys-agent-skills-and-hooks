#!/usr/bin/env python3
"""Trust Pyramid Base Hook: Remind active Gemini/Antigravity/Codex chats of unread mandatory skills and pending post-edit gates."""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import sys
import time
from pathlib import Path

INDEX_PATH = Path(str(Path.home()) + "/.agents/workspace/reports/skill-audit-2026-09-06/routing-index.json")
GEMINI_BRAIN_GLOB = str(Path.home() / ".gemini/antigravity/brain/*/.system_generated/logs/transcript.jsonl")
CODEX_SESSION_GLOB = str(Path.home() / ".codex/sessions/*/*/*/*.jsonl")
SKILL_RE = re.compile(r"skills/([a-zA-Z0-9_-]+)/SKILL\.md")
EDIT_RE = re.compile(r'"(write_file|edit_file|replace_file_content|apply_patch)"')
LINEAR_RE = re.compile(r"(linear_save_issue|linear_list_issues|linear_get_issue|linear_create|linear_update|skills/linear/SKILL\.md|composio[^\n]{0,60}linear)", re.I)
GEMINI_SKILL_DIR = Path.home() / ".gemini/config/skills"
CODEX_SKILL_DIR = Path.home() / ".codex/skills"


def load_mandatory(runtime: str) -> dict[str, str]:
    if not INDEX_PATH.exists():
        return {}
    data = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
    by_rt = data.get("mandatory_sources_by_runtime", {})
    if runtime == "codex":
        rt_map = by_rt.get("codex", {})
        fallback_dir = CODEX_SKILL_DIR
    else:
        rt_map = by_rt.get("gemini", {})
        fallback_dir = GEMINI_SKILL_DIR
    agy_map = by_rt.get("antigravity", {})
    result: dict[str, str] = {}
    for name in data.get("mandatory", []):
        local_candidate = fallback_dir / name / "SKILL.md"
        if name in rt_map:
            result[name] = str(rt_map[name])
        elif local_candidate.exists():
            result[name] = str(local_candidate)
        elif runtime != "codex" and name in agy_map:
            result[name] = str(agy_map[name])
        else:
            result[name] = ""
    return result


def inspect_active_chat(runtime: str) -> dict:
    pattern = CODEX_SESSION_GLOB if runtime == "codex" else GEMINI_BRAIN_GLOB
    files = glob.glob(pattern)
    state = {
        "read_skills": set(),
        "last_edit_line": 0,
        "last_verify_line": 0,
        "last_secret_line": 0,
        "has_linear": False,
    }
    if not files:
        return state
    latest = max(files, key=os.path.getmtime)
    if time.time() - os.path.getmtime(latest) > 1800:
        return state
    with open(latest, encoding="utf-8", errors="ignore") as f:
        for idx, line in enumerate(f, 1):
            if "read_file" in line or "ctx_read" in line or "Showing lines" in line or "exec_command" in line:
                for match in SKILL_RE.findall(line):
                    state["read_skills"].add(match)
            if EDIT_RE.search(line) and ("functionCall" in line or "toolCall" in line or '"name":' in line or '"type":"function_call"' in line):
                state["last_edit_line"] = idx
            if "trust-pyramid-verify.sh" in line and ("run_command" in line or "ctx_shell" in line or "exec_command" in line):
                state["last_verify_line"] = idx
            if "secret_scan.py" in line and ("run_command" in line or "ctx_shell" in line or "exec_command" in line):
                state["last_secret_line"] = idx
            if LINEAR_RE.search(line) and ("read_file" in line or "call_mcp_tool" in line or "run_command" in line or "functionCall" in line or "exec_command" in line):
                state["has_linear"] = True
    return state


def main() -> int:
    try:
        parser = argparse.ArgumentParser(add_help=False)
        parser.add_argument("--runtime", default="gemini", choices=("gemini", "codex"))
        args, _ = parser.parse_known_args()

        mandatory = load_mandatory(args.runtime)
        if not mandatory:
            return 0
        state = inspect_active_chat(args.runtime)
        missing = [(name, path) for name, path in mandatory.items() if name not in state["read_skills"]]
        lines: list[str] = []
        if missing:
            lines.append(
                "Skill Enforcer (Base Hook): For substantive tasks, read unread mandatory SKILL.md files before acting:"
            )
            for name, path in missing:
                lines.append(f"- {name}: {path}" if path else f"- {name}")
            if args.runtime == "gemini":
                lines.append(
                    "Conditional Google Cloud skills (gcloud, finding-google-skills, google-cloud-recipe-auth, "
                    "google-cloud-recipe-onboarding) apply when their domain matches."
                )
        if state["last_edit_line"] > 0:
            if state["last_verify_line"] < state["last_edit_line"]:
                lines.append("Pending verification: run trust-pyramid-verify.sh before claiming completion.")
            if state["last_secret_line"] < state["last_edit_line"]:
                lines.append("Pending security scan: run python3 /Users/user/.agents/workspace/scripts/secret_scan.py.")
            if not state["has_linear"]:
                lines.append("Pending Linear pre-work: check/update matching Linear issue (In Progress) before continuing edits.")
        if not lines:
            return 0
        event_name = "UserPromptSubmit" if args.runtime == "codex" else "BeforeAgent"
        out = {
            "hookSpecificOutput": {
                "hookEventName": event_name,
                "additionalContext": "\n".join(lines),
            }
        }
        sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
    except Exception:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
