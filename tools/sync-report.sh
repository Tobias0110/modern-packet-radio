#!/bin/bash
# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 Tobias Ecker and Matthias Preymann
# tools/sync-report.sh : package everything the planning assistant needs to stay in sync, without uploading the whole repo.
# Usage:  tools/sync-report.sh [base-ref]     (default base: tag "claude-sync" = last state the assistant has seen)
# First time:  git tag claude-sync 6245b0d     (the last commit that was delivered as a zip)
# Output: sync/sync-<timestamp>.zip containing report.md (commit list, changed files, test summary, diffs of docs) and a git bundle with the new commits.
# After uploading the zip:  git tag -f claude-sync
set -u
BASE=${1:-claude-sync}
cd "$(git rev-parse --show-toplevel)"
git rev-parse --verify -q "$BASE" >/dev/null || { echo "Base ref '$BASE' not found. Create it: git tag claude-sync <last-shared-commit>"; exit 1; }
STAMP=$(date +%Y%m%d-%H%M); OUT=sync; mkdir -p "$OUT"
R="$OUT/report-$STAMP.md"
{
  echo "# Sync report $STAMP"; echo
  if [ -n "${OWNER_ACTIONS:-}" ]; then echo "## Open owner actions"; printf '%s\n' "$OWNER_ACTIONS"; echo; fi
  echo "Base: $(git rev-parse --short "$BASE")   Head: $(git rev-parse --short HEAD)   Branch: $(git branch --show-current)"; echo
  echo "## Commits since base"; git log --format='- %h %s' "$BASE"..HEAD; echo
  echo "## Files changed (stat)"; git diff --stat "$BASE"..HEAD; echo
  echo "## Uncommitted changes"; git status --short; echo
  echo "## Tests (last lines)"; (python3 tools/test_stamp.py check || python3 -m pytest -q 2>&1 | tail -6); echo
  echo "## Field commands (tools/check_field_commands.py: every python -m command of the field documents against the code; failures are reported, the sync goes on)"
  (python3 tools/check_field_commands.py --quiet 2>&1 | tail -12); echo
  echo "## Index (tools/make_index.py --check: docs/INDEX.md current? STALE -> run python3 tools/make_index.py and commit)"
  (python3 tools/make_index.py --check 2>&1 | tail -3 | sed -e 's/^docs\/INDEX.md is STALE.*/STALE: &/' -e 's/^docs\/INDEX.md OK$/OK: docs\/INDEX.md current/'); echo
  echo "## Reused"
  echo "Reused: ${REUSED:-<existing code/docs reused by this task>}"; [ -n "$REUSED" ] || echo "(Claude Code: set REUSED=\"...\" when running this script, after tools/find_existing.py; 'nothing found' with the searches tried if nothing existed)"; echo
  echo "## Diff of planning files (ROADMAP, ADRs, tasks, CLAUDE.md, docs/test-plan.md)"
  git diff "$BASE"..HEAD -- ROADMAP.md docs/decisions tasks CLAUDE.md docs/test-plan.md
} > "$R" 2>&1
git bundle create "$OUT/commits-$STAMP.bundle" "$BASE"..HEAD 2>/dev/null || echo "(no new commits to bundle)" >> "$R"
( cd "$OUT" && zip -q "sync-$STAMP.zip" "report-$STAMP.md" $(ls "commits-$STAMP.bundle" 2>/dev/null) )
echo "Created $OUT/sync-$STAMP.zip. Upload it, then run: git tag -f claude-sync"
