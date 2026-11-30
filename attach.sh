#!/bin/bash
# Attach to a sandboxed job's live Claude Code window.
#
#   attach.sh <project>-<slug>     e.g. attach.sh miniset-fix-tabs
#   attach.sh --list               running sandboxes and their state
set -u

if [ "${1:-}" = "--list" ] || [ -z "${1:-}" ]; then
  docker ps -a --filter label=ccjob=1 \
    --format 'table {{.Names}}\t{{.Status}}\t{{.CreatedAt}}'
  exit 0
fi

name="${1#ccjob-}"
container="ccjob-$name"
session="job-$name"

if ! docker ps -a --format '{{.Names}}' | grep -qx "$container"; then
  echo "no such sandbox: $container" >&2
  echo "list them: $0 --list" >&2
  exit 1
fi
if ! docker ps --format '{{.Names}}' | grep -qx "$container"; then
  echo "$container exists but is not running." >&2
  echo "start it: docker start $container" >&2
  exit 1
fi

exec docker exec -it --user "$(id -u):$(id -g)" "$container" tmux attach -t "$session"
