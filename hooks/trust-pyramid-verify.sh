#!/usr/bin/env bash
# Trust Pyramid Base + Middle Layer: Deterministic verification gate for Codex & Gemini
# Usage: trust-pyramid-verify.sh [repo_dir]
set -euo pipefail

DIR="${1:-.}"
cd "$DIR"

CHECKS_RUN=0
echo "=== Trust Pyramid Verification Gate ($DIR) ==="

# Helper to collect target files (staged + unstaged + untracked if git repo, else all)
collect_changed_or_all() {
  local pattern="$1"
  if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    {
      git diff --cached --name-only --diff-filter=ACM 2>/dev/null || true
      git diff --name-only --diff-filter=ACM 2>/dev/null || true
      git ls-files --others --exclude-standard 2>/dev/null || true
    } | sort -u | grep -E "$pattern" || true
  else
    find . -maxdepth 4 -not -path '*/.*' -not -path '*/node_modules/*' | grep -E "$pattern" || true
  fi
}

# 1. Em-dash check across staged, unstaged, AND untracked text/code files
TEXT_FILES=$(collect_changed_or_all '\.(md|mdx|txt|py|ts|tsx|js|jsx)$')
if [ -n "$TEXT_FILES" ]; then
  CHECKS_RUN=$((CHECKS_RUN + 1))
  echo "[RUN] Em-dash check on changed/untracked files"
  EM_DASH=$'\xe2\x80\x94'
  while IFS= read -r f; do
    [ -f "$f" ] || continue
    if grep -n "$EM_DASH" "$f" >/dev/null 2>&1; then
      echo "FAIL: Em-dash found in $f:"
      grep -n "$EM_DASH" "$f" | head -n 5
      exit 1
    fi
  done <<< "$TEXT_FILES"
fi

# 2. Shell script syntax check (.sh)
SH_FILES=$(collect_changed_or_all '\.sh$')
if [ -n "$SH_FILES" ]; then
  CHECKS_RUN=$((CHECKS_RUN + 1))
  echo "[RUN] Shell syntax check (bash -n)"
  while IFS= read -r f; do
    [ -f "$f" ] || continue
    bash -n "$f"
  done <<< "$SH_FILES"
fi

# 3. JSON syntax check (.json)
JSON_FILES=$(collect_changed_or_all '\.json$')
if [ -n "$JSON_FILES" ]; then
  CHECKS_RUN=$((CHECKS_RUN + 1))
  echo "[RUN] JSON syntax check"
  while IFS= read -r f; do
    [ -f "$f" ] || continue
    python3 -m json.tool "$f" >/dev/null
  done <<< "$JSON_FILES"
fi

# 4. Python checks (even without pyproject.toml)
PY_FILES=$(collect_changed_or_all '\.py$')
if [ -n "$PY_FILES" ]; then
  CHECKS_RUN=$((CHECKS_RUN + 1))
  echo "[RUN] Python syntax check (py_compile)"
  while IFS= read -r f; do
    [ -f "$f" ] || continue
    python3 -m py_compile "$f"
  done <<< "$PY_FILES"
fi
if [ -f "pyproject.toml" ] || [ -f "pytest.ini" ] || [ -f "setup.py" ] || [ -d "tests" ]; then
  if command -v ruff >/dev/null 2>&1; then
    CHECKS_RUN=$((CHECKS_RUN + 1))
    echo "[RUN] ruff check"
    ruff check .
  fi
  if command -v pytest >/dev/null 2>&1; then
    CHECKS_RUN=$((CHECKS_RUN + 1))
    echo "[RUN] pytest"
    pytest -q
  fi
fi

# 5. TypeScript / Node checks
if [ -f "package.json" ]; then
  if grep -q '"typecheck"' package.json; then
    CHECKS_RUN=$((CHECKS_RUN + 1)); echo "[RUN] npm run typecheck"; npm run typecheck
  elif [ -f "tsconfig.json" ]; then
    CHECKS_RUN=$((CHECKS_RUN + 1)); echo "[RUN] tsc --noEmit"; npx tsc --noEmit
  fi
  if grep -q '"lint"' package.json; then
    CHECKS_RUN=$((CHECKS_RUN + 1)); echo "[RUN] npm run lint"; npm run lint
  fi
  if grep -q '"test"' package.json; then
    CHECKS_RUN=$((CHECKS_RUN + 1)); echo "[RUN] npm test"; npm test -- --run 2>/dev/null || npm test
  fi
fi

# 6. SwiftPM checks
if [ -f "Package.swift" ]; then
  if command -v swiftlint >/dev/null 2>&1; then
    CHECKS_RUN=$((CHECKS_RUN + 1)); echo "[RUN] swiftlint"; swiftlint
  fi
  CHECKS_RUN=$((CHECKS_RUN + 1)); echo "[RUN] swift test"; swift test
fi

# 7. Secret scan if available
if [ -x "$HOME/.agents/workspace/scripts/secret_scan.py" ]; then
  CHECKS_RUN=$((CHECKS_RUN + 1))
  echo "[RUN] secret_scan.py"
  python3 $HOME/.agents/workspace/scripts/secret_scan.py .
fi

if [ "$CHECKS_RUN" -eq 0 ]; then
  echo "WARN: 0 applicable checks ran in $DIR (no matching changed/project files)."
  exit 0
fi

echo "PASS: $CHECKS_RUN Trust Pyramid check(s) succeeded."
