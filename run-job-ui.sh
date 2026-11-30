#!/bin/bash
# Runs one job inside tmux: a full interactive Claude Code session with
# permissions bypassed, visible on the pane, plus report hooks that post back to
# the manager who asked.
# Usage: run-job-ui.sh <job-dir> <workdir> <project> <slug> <manager>
set -u

JOB="$1"; WORKDIR="$2"; PROJECT="$3"; SLUG="$4"; MANAGER="$5"
CCJ="${CCJOB_HOME:-$(cd "$(dirname "$0")" && pwd)}"

cd "$WORKDIR" || { echo "no work folder: $WORKDIR" > "$JOB/error.log"; exit 1; }

# A git that refuses to push, so a bypassed job cannot publish anything.
export PATH="$CCJ/bin:$PATH"

# Pick the report destination: manager first, then project, then shared.
# "Studio Manager" -> studio-manager -> studio, so a manager name with the
# suffix still finds the department hook.
slugify=$(printf '%s' "$MANAGER" | tr 'A-Z ' 'a-z-' | tr -cd 'a-z0-9-')
hook="$CCJ/hooks/managers/${slugify}.env"
[ -f "$hook" ] || hook="$CCJ/hooks/managers/${slugify%-manager}.env"
[ -f "$hook" ] || hook="$CCJ/hooks/${PROJECT}.env"
[ -f "$hook" ] || hook="$CCJ/.webhook"
if [ -f "$hook" ]; then
  # shellcheck disable=SC1090
  . "$hook"
fi
export CCJOB_WEBHOOK_URL CCJOB_WEBHOOK_BEARER
export CCJOB_PROJECT="$PROJECT" CCJOB_SLUG="$SLUG" CCJOB_MANAGER="$MANAGER" CCJOB_JOB="$JOB"
export CCJOB_WORKDIR="$WORKDIR"

# Standing instructions appended to every brief.
{
  cat "$JOB/brief.txt"
  printf '\n\n---\n## Standing instructions for this job\n'
  printf -- '- Work only in this worktree on this branch. Never `git push`, merge, tag, release, or deploy.\n'
  printf -- '- Keep a `SUMMARY.md` at the top of the worktree. After each coherent step, update it with: what changed, how you verified it, what is left, and anything you need decided.\n'
  printf -- '- If you need a decision, put it at the very top of SUMMARY.md under "## Needs a decision" and state it plainly in your reply.\n'
  printf -- '- Do not run headless or start other Claude sessions. You are the session.\n'
  printf -- '- Never run a command that waits for a person or a password: sudo, ssh, npm login, an editor with no file argument. A job that needs those stops and says so.\n'
  printf -- '- The interactive question tool is disabled. If you need a decision, it goes at the top of SUMMARY.md under "## Needs a decision", and you stop.\n'
} > "$JOB/prompt.txt"

# The Stop hook must call this install's hook-report.py. Build a settings file
# for this job with the real path in place of the __CCJ__ placeholder.
python3 - "$CCJ/lib/job-settings.json" "$JOB/settings.json" "$CCJ" <<'PY'
import json, sys
src, dst, ccj = sys.argv[1:4]
with open(src) as handle:
    data = json.load(handle)
for groups in data.get("hooks", {}).values():
    for group in groups:
        for hook in group.get("hooks", []):
            hook["command"] = hook["command"].replace("__CCJ__", ccj)
with open(dst, "w") as handle:
    json.dump(data, handle, indent=2)
    handle.write("\n")
PY

echo "job:     $SLUG"
echo "project: $PROJECT"
echo "manager: $MANAGER"
echo "folder:  $WORKDIR"
echo "job dir: $JOB"
echo "report:  ${CCJOB_WEBHOOK_URL:-none}"
echo

claude --dangerously-skip-permissions --settings "$JOB/settings.json" \
  --disallowedTools AskUserQuestion --strict-mcp-config \
  "$(cat "$JOB/prompt.txt")"
code=$?

if [ "$code" -eq 0 ]; then status=finished; else status=failed; fi
echo
echo "status: $status (exit $code)"

python3 "$CCJ/lib/end-report.py" "$JOB" "$WORKDIR" "$PROJECT" "$SLUG" "$MANAGER" "$status" "$code"
echo "report sent" > "$JOB/status.txt"
echo
echo "job finished — this window stays open so you can read it. Close it with: tmux kill-session -t job-${PROJECT}-${SLUG}"
exec bash
