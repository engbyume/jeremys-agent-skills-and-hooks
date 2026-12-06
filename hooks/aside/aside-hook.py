#!/usr/bin/env python3
"""Deterministic preflight, postflight, and watchdog hooks for Aside projects & routines."""

from __future__ import annotations

import argparse
import datetime as dt
import glob
import json
import os
import re
import sqlite3
import subprocess
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from zoneinfo import ZoneInfo

ASIDE_ROOT = Path.home() / ".aside/u/0"
STATE_DB = ASIDE_ROOT / "state.db"
SETTINGS_JSON = ASIDE_ROOT / "settings.json"
HOOKS_DIR = ASIDE_ROOT / "hooks"
REPORTS_DIR = HOOKS_DIR / "reports"
STATE_FILE = HOOKS_DIR / "watchdog-state.json"
LOG_FILE = HOOKS_DIR / "hooks.log"
CHICAGO = ZoneInfo("America/Chicago")

ROUTINES = {
    "gzZil0432gTSgk2L": "todoist-primary",
    "vd9Angha84snOru0": "todoist-recovery",
    "cL72dtkNNCf4fF21": "gpt-projects-sync",
}

SCHOOL_PROJECT_ID = "<TODOIST_SCHOOL_PROJECT_ID>"
EM_DASH = "\u2014"

AI_CLICHE_PHRASES = [
    r"\bdelve\b", r"\btapestry\b", r"\btestament to\b", r"\bbeacon of\b",
    r"\bmultifaceted\b", r"\bnuanced\b", r"\bunderscore[sd]?\b", r"\bpivotal\b",
    r"\bin today'?s society\b", r"\bthroughout history\b", r"\bsince the dawn of\b",
    r"\bat its core\b", r"\bin conclusion\b.*\bultimately\b",
]

AI_DEFAULT_TOPICS = {
    "freedom", "justice", "courage", "hope", "love", "power", "greed",
    "ambition", "betrayal", "resilience", "identity", "perseverance",
    "truth", "fate", "loyalty", "honor", "revenge", "guilt",
}

PROHIBITED_TODOIST_PATTERNS = [
    (r"\bcomposio\b", "Prohibited Composio CLI/connector reference"),
    (r"api\.todoist\.com", "Prohibited Todoist REST/Sync API URL"),
    (r"instructure\.com/api", "Prohibited Canvas API URL"),
    (r"Meta\+W|page\.close\(|chrome\.tabs\.remove", "Prohibited raw tab close method"),
]


def log(msg: str) -> None:
    HOOKS_DIR.mkdir(parents=True, exist_ok=True)
    ts = dt.datetime.now(CHICAGO).strftime("%Y-%m-%d %H:%M:%S %Z")
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(f"[{ts}] {msg}\n")


def notify(title: str, body: str) -> None:
    safe_title = title.replace('"', "'")
    safe_body = body.replace('"', "'")[:200]
    try:
        subprocess.run(
            ["/usr/bin/osascript", "-e", f'display notification "{safe_body}" with title "{safe_title}"'],
            check=False,
            capture_output=True,
            timeout=5,
        )
    except Exception:
        pass


def ro_db() -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{STATE_DB}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def find_session_dir(session_id: str) -> Path | None:
    sid_low = session_id.lower()
    matches = [
        p for p in sorted((ASIDE_ROOT / "sessions").glob("*_*"))
        if p.is_dir() and p.name.split("_", 1)[-1].lower() == sid_low
    ]
    return matches[-1] if matches else None


def load_session_transcript(session_id: str) -> tuple[bool, list[dict], list[str], str | None, str]:
    """Load transcript from legacy messages.jsonl OR new state.db session_turns + .internal/."""
    sdir = find_session_dir(session_id)
    jsonl_path = (sdir / "messages.jsonl") if sdir else None
    if jsonl_path and jsonl_path.exists():
        tool_calls: list[dict] = []
        assistant_texts: list[str] = []
        stop_error: str | None = None
        with open(jsonl_path, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if obj.get("stopReason") == "error":
                    stop_error = obj.get("errorMessage") or "unknown error"
                for container in (obj, obj.get("message") if isinstance(obj.get("message"), dict) else {}):
                    content = container.get("content")
                    if not isinstance(content, list):
                        continue
                    for item in content:
                        if not isinstance(item, dict):
                            continue
                        itype = item.get("type")
                        if itype in ("toolCall", "tool-call", "tool_use"):
                            tool_calls.append(item)
                        elif itype == "text" and isinstance(item.get("text"), str):
                            assistant_texts.append(item["text"])
        return True, tool_calls, assistant_texts, stop_error, "jsonl"

    # New Aside format: state.db session_turns + optional .internal/
    conn = ro_db()
    turns = conn.execute(
        "SELECT final_assistant_message, abort_reason, trailing_messages FROM session_turns WHERE LOWER(session_id)=LOWER(?) ORDER BY id ASC",
        (session_id,),
    ).fetchall()
    conn.close()
    if not turns and not (sdir and (sdir / ".internal").exists()):
        return False, [], [], None, "missing"

    assistant_texts = []
    stop_error = None
    for t in turns:
        if t["abort_reason"]:
            stop_error = str(t["abort_reason"])
        for col in ("final_assistant_message", "trailing_messages"):
            raw = t[col]
            if not raw:
                continue
            try:
                msgs = json.loads(raw)
            except Exception:
                continue
            if not isinstance(msgs, list):
                continue
            for m in msgs:
                if not isinstance(m, dict):
                    continue
                if m.get("stopReason") == "error":
                    stop_error = m.get("errorMessage") or stop_error or "unknown error"
                for c in m.get("content", []) if isinstance(m.get("content"), list) else []:
                    if isinstance(c, dict) and c.get("type") == "text" and isinstance(c.get("text"), str):
                        assistant_texts.append(c["text"])
    return True, [], assistant_texts, stop_error, "session_turns"


def check_em_dash_in_docx(docx_path: Path) -> int:
    count = 0
    try:
        with zipfile.ZipFile(docx_path) as zf:
            for name in zf.namelist():
                if name.startswith("word/") and name.endswith(".xml"):
                    data = zf.read(name).decode("utf-8", errors="ignore")
                    count += data.count(EM_DASH)
    except Exception:
        return -1
    return count


def check_docx_formatting(docx_path: Path) -> list[str]:
    issues: list[str] = []
    try:
        with zipfile.ZipFile(docx_path) as zf:
            if "word/document.xml" not in zf.namelist():
                return ["missing word/document.xml"]
            xml_bytes = zf.read("word/document.xml")
            root = ET.fromstring(xml_bytes)
            ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
            for pgMar in root.findall(".//w:pgMar", ns):
                for side in ("top", "bottom", "left", "right"):
                    val = pgMar.get(f"{{{ns['w']}}}{side}")
                    if val and val != "1440":
                        issues.append(f"margin {side}={val} (expected 1440 twips / 1in)")
                        break
    except Exception as exc:
        issues.append(f"docx parse error: {exc}")
    return issues


def extract_docx_text(docx_path: Path) -> str:
    try:
        with zipfile.ZipFile(docx_path) as zf:
            if "word/document.xml" not in zf.namelist():
                return ""
            root = ET.fromstring(zf.read("word/document.xml"))
            return " ".join(t.text for t in root.iter() if t.tag.endswith("}t") and t.text)
    except Exception:
        return ""


def check_originality(choice: str | None = None, candidates: str | None = None, text: str | None = None, file_path: Path | None = None) -> dict:
    findings: list[str] = []
    warnings: list[str] = []

    if candidates is not None:
        items = [c.strip() for c in candidates.split(",") if c.strip()]
        if len(items) < 5:
            findings.append(f"Only {len(items)} candidates provided; brainstorm at least 5 distinct ideas before choosing")
        if choice and items and choice.strip().lower() == items[0].lower():
            warnings.append(f"Chosen idea {choice!r} is candidate #1; verify you discarded the obvious first-pick AI defaults")

    if choice:
        norm = choice.strip().lower()
        if norm in AI_DEFAULT_TOPICS:
            findings.append(f"Chosen word/topic {choice!r} is a top AI-default cliche; pick a more specific or unexpected word/angle")

    body = text or ""
    if file_path and file_path.exists():
        if file_path.suffix.lower() == ".docx":
            body = extract_docx_text(file_path)
        else:
            body = file_path.read_text(encoding="utf-8", errors="ignore")

    if body:
        for pat in AI_CLICHE_PHRASES:
            hits = re.findall(pat, body, re.IGNORECASE)
            if hits:
                warnings.append(f"AI-cliche phrasing detected ({hits[0]!r}); replace with plain, original wording")

    return {"ok": len(findings) == 0, "findings": findings, "warnings": warnings}


def check_todoist_due_line(due_line: str, source_line: str) -> list[str]:
    issues: list[str] = []
    if not re.match(r"^Due (Mon|Tues|Wed|Thurs|Fri|Sat|Sun), [A-Z][a-z]+\.? \d{1,2}(st|nd|rd|th)( \[-1 (\d{2}|DD)\])?$", due_line.strip()):
        issues.append(f"Invalid Due line format: {due_line!r}")
    if not source_line.strip().startswith("Source: "):
        issues.append(f"Second line must start with 'Source: ': {source_line!r}")
    return issues


def preflight_todoist(is_recovery: bool = False) -> dict:
    findings: list[str] = []
    warnings: list[str] = []
    now = dt.datetime.now(CHICAGO)
    today_str = now.strftime("%Y-%m-%d")
    eng_end = (now + dt.timedelta(days=28)).strftime("%Y-%m-%d")
    norm_end = (now + dt.timedelta(days=14)).strftime("%Y-%m-%d")

    conn = ro_db()
    qc = conn.execute("PRAGMA quick_check;").fetchone()[0]
    if qc != "ok":
        findings.append(f"state.db quick_check failed: {qc}")

    # Check backup freshness
    backup = ASIDE_ROOT / "routine-backups/todoist-assignments-sync-INSTRUCTIONS.md"
    prompt_md = ASIDE_ROOT / "memory/routines/todoist-assignments-sync/PROMPT.md"
    memory_md = ASIDE_ROOT / "memory/routines/todoist-assignments-sync/MEMORY.md"
    if not backup.exists():
        findings.append("Missing todoist-assignments-sync-INSTRUCTIONS.md backup")
    else:
        b_mtime = backup.stat().st_mtime
        for src in (prompt_md, memory_md):
            if src.exists() and src.stat().st_mtime > b_mtime + 60:
                warnings.append(f"Backup older than {src.name}; refresh backup before writes")

    # Check today's primary runs
    rows = conn.execute(
        "SELECT id, status, datetime(created_at,'unixepoch','localtime') AS c FROM sessions WHERE routine_id='gzZil0432gTSgk2L' ORDER BY created_at DESC LIMIT 5"
    ).fetchall()
    today_primary = [dict(r) for r in rows if r["c"].startswith(today_str)]
    if is_recovery:
        if not today_primary:
            warnings.append(f"No primary session found for {today_str}; recovery needed")
        elif any(r["status"] != "idle" for r in today_primary):
            warnings.append(f"Today primary has non-idle status: {today_primary}")

    # Check stale legacy routines_v1
    v1 = conn.execute("SELECT id, state, next_run_at FROM routines_v1 WHERE state='active'").fetchall()
    if v1:
        warnings.append(f"Legacy active routines_v1 rows present: {[dict(r) for r in v1]}")
    conn.close()

    return {
        "target": "todoist-recovery" if is_recovery else "todoist",
        "window_normal": f"{today_str}..{norm_end}",
        "window_engineering": f"{today_str}..{eng_end}",
        "today_primary_sessions": today_primary,
        "ok": len(findings) == 0,
        "findings": findings,
        "warnings": warnings,
    }


def postflight_todoist(session_id: str | None = None, is_recovery: bool = False) -> dict:
    findings: list[str] = []
    warnings: list[str] = []
    rid = "vd9Angha84snOru0" if is_recovery else "gzZil0432gTSgk2L"
    conn = ro_db()
    if not session_id:
        row = conn.execute(
            "SELECT id, status, datetime(created_at,'unixepoch','localtime') AS c FROM sessions WHERE routine_id=? ORDER BY created_at DESC LIMIT 1",
            (rid,),
        ).fetchone()
        session_id = row["id"] if row else None
        status = row["status"] if row else "missing"
    else:
        row = conn.execute("SELECT id, status FROM sessions WHERE LOWER(id)=LOWER(?)", (session_id,)).fetchone()
        if row:
            session_id = row["id"]
        status = row["status"] if row else "missing"
    conn.close()

    if not session_id:
        return {"target": rid, "ok": False, "findings": ["No session found"], "warnings": []}

    if status != "idle":
        findings.append(f"Session {session_id} ended with status={status!r} (expected 'idle')")

    found, tool_calls, texts, stop_error, fmt = load_session_transcript(session_id)
    if not found:
        findings.append(f"Transcript missing for session {session_id}")
        return {"target": rid, "session_id": session_id, "ok": False, "findings": findings, "warnings": warnings}

    if stop_error:
        findings.append(f"Session {session_id} error: {stop_error}")

    close_tab_calls = 0
    todoist_write_seen = False
    view_options_checked = False
    school_verified = False

    for tc in tool_calls:
        name = tc.get("name", "")
        args_str = json.dumps(tc.get("arguments", {}))
        for pat, desc in PROHIBITED_TODOIST_PATTERNS:
            if re.search(pat, args_str, re.IGNORECASE):
                findings.append(f"{desc} in {name} call")
        if name == "repl":
            close_tab_calls += len(re.findall(r"\bcloseTab\b", args_str))
            if SCHOOL_PROJECT_ID in args_str:
                school_verified = True
            if re.search(r"(Add task|Save changes|btn-save|createTask|editTask|deleteTask|completeTask|click\(['\"].*(Save|Add task|Delete|Complete))", args_str, re.IGNORECASE):
                todoist_write_seen = True
            if re.search(r"View Options|View\b", args_str):
                view_options_checked = True

    if todoist_write_seen and not school_verified:
        warnings.append("Todoist write detected without explicit SCHOOL project ID in REPL args")
    if todoist_write_seen and not view_options_checked:
        warnings.append("Todoist write detected without View Options check/restoration in REPL")
    if close_tab_calls > 12:
        warnings.append(f"High closeTab call count ({close_tab_calls}); check 2-attempt-per-tab limit")

    if texts and "<TODOIST_SCHOOL_PROJECT_ID>" not in "\n".join(texts[-3:]) and todoist_write_seen:
        warnings.append("Final report did not cite SCHOOL project ID <TODOIST_SCHOOL_PROJECT_ID> after writes")

    return {
        "target": "todoist-recovery" if is_recovery else "todoist-primary",
        "session_id": session_id,
        "status": status,
        "tool_calls": len(tool_calls),
        "close_tab_calls": close_tab_calls,
        "ok": len(findings) == 0,
        "findings": findings,
        "warnings": warnings,
    }


def preflight_gpt_sync() -> dict:
    findings: list[str] = []
    warnings: list[str] = []
    conn = ro_db()
    qc = conn.execute("PRAGMA quick_check;").fetchone()[0]
    conn.close()
    if qc != "ok":
        findings.append(f"state.db quick_check failed: {qc}")

    guard_log = ASIDE_ROOT / "scripts/gpt-context-guard.log"
    if guard_log.exists() and guard_log.stat().st_size > 5 * 1024 * 1024:
        warnings.append(f"gpt-context-guard.log is {guard_log.stat().st_size // (1024*1024)} MB; rotate recommended")

    backup = ASIDE_ROOT / "routine-backups/gpt-projects-sync-INSTRUCTIONS.md"
    mem = ASIDE_ROOT / "memory/routines/cL72dtkNNCf4fF21/MEMORY.md"
    if not backup.exists():
        findings.append("Missing gpt-projects-sync-INSTRUCTIONS.md")
    elif mem.exists() and mem.stat().st_mtime > backup.stat().st_mtime + 60:
        warnings.append("gpt-projects-sync-INSTRUCTIONS.md older than MEMORY.md")

    return {"target": "gpt-projects-sync", "ok": len(findings) == 0, "findings": findings, "warnings": warnings}


def postflight_gpt_sync(session_id: str | None = None) -> dict:
    findings: list[str] = []
    warnings: list[str] = []
    conn = ro_db()
    if not session_id:
        row = conn.execute(
            "SELECT id, status FROM sessions WHERE routine_id='cL72dtkNNCf4fF21' ORDER BY created_at DESC LIMIT 1"
        ).fetchone()
        session_id = row["id"] if row else None
        status = row["status"] if row else "missing"
    else:
        row = conn.execute("SELECT id, status FROM sessions WHERE LOWER(id)=LOWER(?)", (session_id,)).fetchone()
        if row:
            session_id = row["id"]
        status = row["status"] if row else "missing"
    conn.close()

    if not session_id:
        return {"target": "gpt-projects-sync", "ok": False, "findings": ["No session found"], "warnings": []}
    if status != "idle":
        findings.append(f"Session {session_id} ended with status={status!r}")

    found, tool_calls, texts, stop_error, fmt = load_session_transcript(session_id)
    if not found:
        findings.append(f"Transcript missing for session {session_id}")
        return {"target": "gpt-projects-sync", "session_id": session_id, "ok": False, "findings": findings, "warnings": warnings}

    if stop_error:
        findings.append(f"Session {session_id} error: {stop_error}")

    for tc in tool_calls:
        if tc.get("name") == "repl":
            args_str = json.dumps(tc.get("arguments", {}))
            if re.search(r"AUTOMATIONS", args_str):
                # Ignore mentions inside negative/filter strings only if obvious, flag clicks/navigation
                if re.search(r"click|goto|openTab|navigate", args_str, re.IGNORECASE):
                    findings.append("Potential prohibited AUTOMATIONS project interaction in REPL")

    tail = "\n".join(texts[-3:])
    for required in ("L-UME MASTER", "LIFE MASTER", "ART HISTORY SKETCHBOOK"):
        if required not in tail:
            warnings.append(f"Final output did not confirm {required}")

    return {
        "target": "gpt-projects-sync",
        "session_id": session_id,
        "status": status,
        "ok": len(findings) == 0,
        "findings": findings,
        "warnings": warnings,
    }


def check_project(project: str) -> dict:
    findings: list[str] = []
    warnings: list[str] = []
    pdir = ASIDE_ROOT / "projects" / project
    if not pdir.exists():
        return {"target": project, "ok": False, "findings": [f"Project dir missing: {pdir}"], "warnings": []}

    for docx in sorted(pdir.glob("*.docx")):
        if docx.name.startswith("~$"):
            continue
        em_cnt = check_em_dash_in_docx(docx)
        if em_cnt > 0:
            findings.append(f"{docx.name}: contains {em_cnt} em-dash(es) (-)")
        if project == "english":
            fmt_issues = check_docx_formatting(docx)
            for iss in fmt_issues:
                warnings.append(f"{docx.name}: {iss}")
        if project in ("english", "common-app"):
            orig = check_originality(file_path=docx)
            findings.extend(f"{docx.name}: {x}" for x in orig["findings"])
            warnings.extend(f"{docx.name}: {x}" for x in orig["warnings"])

    for md in sorted(pdir.glob("*.md")):
        if md.name in ("AGENTS.md", "MEMORY.md"):
            continue
        txt = md.read_text(encoding="utf-8", errors="ignore")
        if EM_DASH in txt:
            findings.append(f"{md.name}: contains em-dash (-)")
        if project in ("english", "common-app"):
            orig = check_originality(text=txt)
            findings.extend(f"{md.name}: {x}" for x in orig["findings"])
            warnings.extend(f"{md.name}: {x}" for x in orig["warnings"])

    if project == "common-app" and not (pdir / "AGENTS.md").exists():
        warnings.append("common-app missing AGENTS.md")

    return {"target": project, "ok": len(findings) == 0, "findings": findings, "warnings": warnings}


def run_watchdog() -> dict:
    HOOKS_DIR.mkdir(parents=True, exist_ok=True)
    REPORTS_DIR.mkdir(parents=True, exist_ok=True)

    # Rotate gpt-context-guard.log if > 5 MB
    guard_log = ASIDE_ROOT / "scripts/gpt-context-guard.log"
    if guard_log.exists() and guard_log.stat().st_size > 5 * 1024 * 1024:
        rotated = ASIDE_ROOT / f"scripts/gpt-context-guard.log.{dt.datetime.now().strftime('%Y%m%d-%H%M%S')}"
        guard_log.rename(rotated)
        guard_log.touch()
        log(f"Rotated gpt-context-guard.log -> {rotated.name}")

    state = {}
    if STATE_FILE.exists():
        try:
            state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            state = {}
    seen: dict[str, str] = state.get("seen_sessions", {})

    conn = ro_db()
    rows = conn.execute(
        "SELECT id, routine_id, title, status, updated_at FROM sessions WHERE routine_id IN ('gzZil0432gTSgk2L','vd9Angha84snOru0','cL72dtkNNCf4fF21') AND status != 'running' ORDER BY updated_at DESC LIMIT 20"
    ).fetchall()
    conn.close()

    audited = []
    for r in rows:
        sid = r["id"]
        sig = f"{r['status']}:{r['updated_at']}"
        if seen.get(sid) == sig:
            continue
        rid = r["routine_id"]
        if rid == "gzZil0432gTSgk2L":
            res = postflight_todoist(sid, is_recovery=False)
        elif rid == "vd9Angha84snOru0":
            res = postflight_todoist(sid, is_recovery=True)
        else:
            res = postflight_gpt_sync(sid)
        audited.append(res)
        seen[sid] = sig
        if not res["ok"]:
            msg = f"{r['title']} ({sid}): " + "; ".join(res["findings"])
            log(f"FAIL {msg}")
            notify("Aside Routine Hook Alert", msg)
        elif res["warnings"]:
            log(f"WARN {r['title']} ({sid}): " + "; ".join(res["warnings"]))
        else:
            log(f"OK {r['title']} ({sid})")

    project_results = {p: check_project(p) for p in ("engineering-design", "english", "common-app", "automaitons")}
    for p, pres in project_results.items():
        if not pres["ok"]:
            log(f"PROJECT_FAIL {p}: " + "; ".join(pres["findings"]))

    summary = {
        "checked_at": dt.datetime.now(CHICAGO).isoformat(),
        "newly_audited": audited,
        "projects": project_results,
    }
    (REPORTS_DIR / "latest.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    STATE_FILE.write_text(json.dumps({"seen_sessions": seen}, indent=2) + "\n", encoding="utf-8")
    return summary


def main() -> int:
    ap = argparse.ArgumentParser(description="Aside project & routine verification hooks")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_pre = sub.add_parser("preflight")
    p_pre.add_argument("target", choices=["todoist", "todoist-recovery", "gpt-projects-sync", "engineering-design", "english", "common-app", "all"])

    p_post = sub.add_parser("postflight")
    p_post.add_argument("target", choices=["todoist", "todoist-recovery", "gpt-projects-sync", "engineering-design", "english", "common-app", "all"])
    p_post.add_argument("--session", default=None)

    p_due = sub.add_parser("check-due-line")
    p_due.add_argument("due_line")
    p_due.add_argument("source_line")

    p_orig = sub.add_parser("check-originality")
    p_orig.add_argument("--choice", default=None)
    p_orig.add_argument("--candidates", default=None)
    p_orig.add_argument("--text", default=None)
    p_orig.add_argument("--file", default=None)

    sub.add_parser("watchdog")

    args = ap.parse_args()

    if args.cmd == "watchdog":
        res = run_watchdog()
        print(json.dumps(res, indent=2))
        return 0

    if args.cmd == "check-due-line":
        issues = check_todoist_due_line(args.due_line, args.source_line)
        print(json.dumps({"ok": not issues, "issues": issues}, indent=2))
        return 0 if not issues else 1

    if args.cmd == "check-originality":
        res = check_originality(
            choice=args.choice,
            candidates=args.candidates,
            text=args.text,
            file_path=Path(args.file) if args.file else None,
        )
        print(json.dumps(res, indent=2))
        return 0 if res["ok"] else 1

    results = []
    targets = (
        ["todoist", "todoist-recovery", "gpt-projects-sync", "engineering-design", "english", "common-app"]
        if args.target == "all"
        else [args.target]
    )
    for t in targets:
        if args.cmd == "preflight":
            if t == "todoist":
                results.append(preflight_todoist(False))
            elif t == "todoist-recovery":
                results.append(preflight_todoist(True))
            elif t == "gpt-projects-sync":
                results.append(preflight_gpt_sync())
            else:
                results.append(check_project(t))
        elif args.cmd == "postflight":
            if t == "todoist":
                results.append(postflight_todoist(args.session, False))
            elif t == "todoist-recovery":
                results.append(postflight_todoist(args.session, True))
            elif t == "gpt-projects-sync":
                results.append(postflight_gpt_sync(args.session))
            else:
                results.append(check_project(t))

    print(json.dumps(results if len(results) > 1 else results[0], indent=2))
    return 0 if all(r.get("ok", False) for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
