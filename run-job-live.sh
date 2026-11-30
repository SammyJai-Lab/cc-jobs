#!/bin/bash
# Runs one job inside tmux: headless Claude Code with permissions bypassed,
# printing each step to the window as it happens, then reports the outcome to
# that project's own webhook.
# Usage: run-job-live.sh <job-dir> <workdir> <project> <slug>
set -u
set -o pipefail

JOB="$1"; WORKDIR="$2"; PROJECT="$3"; SLUG="$4"
CCJ="${CCJOB_HOME:-$(cd "$(dirname "$0")" && pwd)}"

cd "$WORKDIR" || { echo "no work folder: $WORKDIR" > "$JOB/error.log"; exit 1; }

# A git that refuses to push, so a bypassed job cannot publish anything.
export PATH="$CCJ/bin:$PATH"

echo "job: $SLUG   project: $PROJECT"
echo "folder: $WORKDIR"
echo

claude --dangerously-skip-permissions -p "$(cat "$JOB/brief.txt")" \
  --output-format stream-json --verbose 2> "$JOB/error.log" \
  | python3 -u "$CCJ/lib/pretty.py" "$JOB" \
  | tee "$JOB/live.log"

code=${PIPESTATUS[0]}
if [ "$code" -eq 0 ]; then status=finished; else status=failed; fi
echo
echo "status: $status (exit $code)"

python3 - "$JOB" "$PROJECT" "$SLUG" "$status" "$code" "$WORKDIR" <<'PY'
import json, sys, os
job, project, slug, status, code, workdir = sys.argv[1:7]
result = ""
try:
    with open(os.path.join(job, "result.json")) as f:
        data = json.load(f)
    result = data.get("result") or json.dumps(data)[:4000]
except Exception as exc:
    result = "could not read the job output: %s" % exc
err = ""
try:
    with open(os.path.join(job, "error.log")) as f:
        err = f.read()[-2000:]
except Exception:
    pass
lines = [
    "Project: %s" % project,
    "Job: %s" % slug,
    "Status: %s (exit %s)" % (status, code),
    "Work folder: %s" % workdir,
    "",
    result.strip() or "(no output)",
]
if err.strip():
    lines += ["", "Errors:", err.strip()]
with open(os.path.join(job, "payload.json"), "w") as f:
    json.dump({"project": project, "job": slug, "status": status,
               "message": "\n".join(lines)}, f)
PY

hook="$CCJ/hooks/${PROJECT}.env"
[ -f "$hook" ] || hook="$CCJ/.webhook"
if [ -f "$hook" ] && [ -z "${CCJOB_NO_POST:-}" ]; then
  # shellcheck disable=SC1090
  . "$hook"
  curl -s -m 30 -X POST "$CCJOB_WEBHOOK_URL" \
    -H "Authorization: Bearer $CCJOB_WEBHOOK_BEARER" \
    -H "Content-Type: application/json" \
    -d @"$JOB/payload.json" > "$JOB/report.log" 2>&1
fi

echo "$status" > "$JOB/status.txt"
