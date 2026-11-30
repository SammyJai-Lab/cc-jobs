#!/bin/bash
# Look at and drive sandboxed jobs from the host.
#
#   sandbox.sh list
#   sandbox.sh pane <project>-<slug> [lines]     # last N lines of the window
#   sandbox.sh send <project>-<slug> "text"      # type a line and press Enter
#   sandbox.sh kill <project>-<slug>             # remove the container
#
# The job's worktree and the files it wrote survive a kill; only the container,
# its tmp files and the tmux window go.
set -u

ccj="${CCJOB_HOME:-$(cd "$(dirname "$0")" && pwd)}"
uidgid="$(id -u):$(id -g)"

use() { echo "usage: $0 list|pane|send|kill <project>-<slug> [text|lines]" >&2; exit 2; }

# Accept either the full container name or the short <project>-<slug>.
full_name() {
  local raw="$1"
  if docker ps -a --format '{{.Names}}' | grep -qx "$raw"; then
    echo "$raw"
  else
    echo "ccjob-$raw"
  fi
}

cmd="${1:-list}"
case "$cmd" in
  list)
    docker ps -a --filter label=ccjob=1 \
      --format 'table {{.Names}}\t{{.Status}}\t{{.CreatedAt}}'
    ;;
  pane)
    name="$(full_name "${2:?}")"; lines="${3:-120}"
    docker exec --user "$uidgid" "$name" \
      tmux capture-pane -pt "job-${name#ccjob-}" -S "-$lines"
    ;;
  send)
    name="$(full_name "${2:?}")"; text="${3:?}"
    docker exec --user "$uidgid" "$name" tmux send-keys -t "job-${name#ccjob-}" "$text" Enter
    ;;
  kill)
    name="$(full_name "${2:?}")"
    docker rm -f "$name"
    ;;
  *)
    use
    ;;
esac
