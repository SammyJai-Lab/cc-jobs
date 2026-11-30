#!/bin/bash
# Runs one job inside the sandbox container's tmux: a full interactive Claude
# Code session with permissions bypassed, plus report hooks that leave the
# report in the job's outbox for the host to post.
# Usage: run-job-sandbox.sh <job-dir> <workdir> <project> <slug> <manager>
set -u

JOB="$1"; WORKDIR="$2"; PROJECT="$3"; SLUG="$4"; MANAGER="$5"
ccj="${CCJOB_HOME:-$(cd "$(dirname "$0")" && pwd)}"

cd "$WORKDIR" || { echo "no work folder: $WORKDIR" > "$JOB/error.log"; exit 1; }

# A git that refuses to push, so a bypassed job cannot publish anything.
export PATH="$ccj/bin:$PATH"

# The report goes to the outbox, not the webhook: a sandboxed job has no token
# and cannot reach the host's loopback. post-outbox.py posts it on the host.
export CCJOB_REPORT_OUTBOX="$JOB/outbox"
export CCJOB_PROJECT="$PROJECT" CCJOB_SLUG="$SLUG" CCJOB_MANAGER="$MANAGER" CCJOB_JOB="$JOB"
export CCJOB_WORKDIR="$WORKDIR"
mkdir -p "$CCJOB_REPORT_OUTBOX"

{
  cat "$JOB/brief.txt"
  printf '\n\n---\n## Standing instructions for this job\n'
  printf -- '- Work only in this worktree on this branch. Never `git push`, merge, tag, release, or deploy.\n'
  printf -- '- Keep a `SUMMARY.md` at the top of the worktree. After each coherent step, update it with: what changed, how you verified it, what is left, and anything you need decided.\n'
  printf -- '- If you need a decision, put it at the very top of SUMMARY.md under "## Needs a decision" and state it plainly in your reply.\n'
  printf -- '- Do not run headless or start other Claude sessions. You are the session.\n'
  printf -- '- Never run a command that waits for a person or a password: sudo, ssh, npm login, an editor with no file argument. A job that needs those stops and says so.\n'
  printf -- '- The interactive question tool is disabled. If you need a decision, it goes at the top of SUMMARY.md under "## Needs a decision", and you stop.\n'
  printf -- '- You are in a sandbox: only this worktree, the job folder and the cc-jobs scripts exist. Anything written elsewhere is lost.\n'
} > "$JOB/prompt.txt"

# The Stop hook must call this install's hook-report.py. Build a settings file
# for this job with the real path in place of the __CCJ__ placeholder. The
# container mounts cc-jobs at the same path, so the host path is correct.
python3 - "$ccj/lib/job-settings.json" "$JOB/settings.json" "$ccj" <<'PY'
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
echo "sandbox: yes (reports go through the host outbox)"
echo

claude --dangerously-skip-permissions --settings "$JOB/settings.json" \
  --disallowedTools AskUserQuestion --strict-mcp-config \
  "$(cat "$JOB/prompt.txt")"
code=$?

if [ "$code" -eq 0 ]; then status=finished; else status=failed; fi
echo
echo "status: $status (exit $code)"

python3 "$ccj/lib/end-report.py" "$JOB" "$WORKDIR" "$PROJECT" "$SLUG" "$MANAGER" "$status" "$code"
echo "report queued" > "$JOB/status.txt"
echo
echo "job finished — this window stays open so you can read it."
echo "close it from the host with: docker rm -f ccjob-${PROJECT}-${SLUG}"
exec bash
