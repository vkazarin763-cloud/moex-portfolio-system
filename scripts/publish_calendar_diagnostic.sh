#!/usr/bin/env bash
set +e

DIAG="reports/moex_calendar_diagnostic.json"
if [ ! -s "$DIAG" ]; then
  mkdir -p reports
  printf '{"status":"missing","note":"diagnostic file was not created"}\n' > "$DIAG"
fi

python - <<'PY'
import json
import os
from pathlib import Path

path = Path("reports/moex_calendar_diagnostic.json")
try:
    data = json.loads(path.read_text(encoding="utf-8"))
except Exception as exc:
    data = {"status": "unreadable", "error": str(exc)}

data["_ci"] = {
    "provider": "CircleCI",
    "pipeline_number": os.getenv("CIRCLE_BUILD_NUM"),
    "workflow_id": os.getenv("CIRCLE_WORKFLOW_ID"),
    "job_number": os.getenv("CIRCLE_BUILD_NUM"),
    "source_branch": os.getenv("CIRCLE_BRANCH"),
    "source_commit": os.getenv("CIRCLE_SHA1"),
    "read_only_research": True,
    "live_trading": False,
}
path.write_text(
    json.dumps(data, ensure_ascii=False, indent=2) + "\n",
    encoding="utf-8",
)
PY

BRANCH="automation/moex-calendar-diagnostics"
git config user.name "circleci-diagnostics"
git config user.email "circleci-diagnostics@users.noreply.github.com"

git fetch origin main
if [ $? -ne 0 ]; then
  echo "DIAGNOSTIC_PUBLISH=SKIPPED reason=unable_to_fetch_main"
  exit 0
fi

if git ls-remote --exit-code --heads origin "$BRANCH" >/dev/null 2>&1; then
  git fetch origin "$BRANCH:refs/remotes/origin/$BRANCH"
  git worktree add -B "$BRANCH" /tmp/moex-calendar-diagnostics "origin/$BRANCH"
else
  git worktree add -b "$BRANCH" /tmp/moex-calendar-diagnostics origin/main
fi
if [ $? -ne 0 ]; then
  echo "DIAGNOSTIC_PUBLISH=SKIPPED reason=unable_to_prepare_branch"
  exit 0
fi

mkdir -p /tmp/moex-calendar-diagnostics/reports/ci_diagnostics
cp "$DIAG" /tmp/moex-calendar-diagnostics/reports/ci_diagnostics/moex_calendar_diagnostic.json
cd /tmp/moex-calendar-diagnostics
git add reports/ci_diagnostics/moex_calendar_diagnostic.json
git commit -m "ci: publish MOEX calendar diagnostic"
if [ $? -ne 0 ]; then
  echo "DIAGNOSTIC_PUBLISH=SKIPPED reason=no_changes_or_commit_failed"
  exit 0
fi

git push origin "HEAD:refs/heads/$BRANCH"
if [ $? -eq 0 ]; then
  echo "DIAGNOSTIC_PUBLISH=SUCCESS branch=$BRANCH path=reports/ci_diagnostics/moex_calendar_diagnostic.json"
else
  echo "DIAGNOSTIC_PUBLISH=FAILED reason=github_push_rejected check_circleci_checkout_permissions"
fi
exit 0
