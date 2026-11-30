#!/bin/bash
# Launch one interactive Claude Code job in its own visible tmux session *inside
# a disposable container*. Same branch/worktree/report behaviour as launch-ui.sh;
# the difference is what the job can reach: this worktree, the job folder and
# the cc-jobs scripts. No home directory, no ssh keys, no docker socket.
#
#   launch-sandbox.sh <project> <slug> "<brief>" [manager]
#
# Attach from the host with:  <this folder>/attach.sh <project>-<slug>
# Files written outside the worktree and the job folder are lost when the
# container is removed.
set -euo pipefail

ccj="${CCJOB_HOME:-$(cd "$(dirname "$0")" && pwd)}"
image="${CCJOB_IMAGE:-cc-job:1}"
project="${1:?usage: launch-sandbox.sh <project> <slug> \"<brief>\" [manager]}"
slug="${2:?usage: launch-sandbox.sh <project> <slug> \"<brief>\" [manager]}"
brief="${3:?usage: launch-sandbox.sh <project> <slug> \"<brief>\" [manager]}"
manager="${4:-Ops}"

case "$slug" in
  *[!a-z0-9-]*) echo "slug must be lowercase letters, digits and dashes" >&2; exit 2 ;;
esac
[ ${#slug} -le 30 ] || { echo "slug must be 30 characters or fewer" >&2; exit 2; }

case "$project" in
  /*) repo="$project" ;;
  "~/"*) repo="$HOME/${project#\~/}" ;;
  *)
    repo=""
    for candidate in "$HOME/projects/$project" "$HOME/$project" "$HOME/Work/$project"; do
      if [ -d "$candidate" ]; then repo="$candidate"; break; fi
    done
    [ -n "$repo" ] || { echo "no such project folder: $project (looked under ~/projects, ~, ~/Work)" >&2; exit 1; }
    ;;
esac
[ -d "$repo" ] || { echo "no such project folder: $repo" >&2; exit 1; }

name=$(basename "$repo" | tr 'A-Z ' 'a-z-' | tr -cd 'a-z0-9-')
date_str=$(date +%Y-%m-%d)
ts=$(date +%Y%m%d-%H%M%S)
job="$ccj/runs/${name}-${slug}-${ts}"
branch_prefix="${CCJOB_BRANCH_PREFIX:-ai-office}"
branch="${branch_prefix}/${date_str}-${slug}"
if [ -d /private/tmp ]; then default_wt_root=/private/tmp; else default_wt_root=/tmp; fi
wt_root="${CCJOB_WORKTREE_ROOT:-$default_wt_root}"
wt="$wt_root/ccjob-${name}-${slug}"
container="ccjob-${name}-${slug}"
session="job-${name}-${slug}"

if docker ps -a --format '{{.Names}}' | grep -qx "$container"; then
  echo "a sandbox with this name still exists: $container" >&2
  echo "read it, then remove it: docker rm -f $container" >&2
  echo "or choose a new slug" >&2
  exit 1
fi

[ -d "$repo/.git" ] || { echo "$repo is not a git repo: the sandbox only works on one." >&2; exit 1; }
if [ -d "$wt" ]; then
  echo "a stale worktree already exists: $wt" >&2
  echo "choose a new slug, or remove it first: git -C '$repo' worktree remove --force '$wt'" >&2
  exit 1
fi
if git -C "$repo" show-ref --verify --quiet "refs/heads/$branch"; then
  echo "branch already exists: $branch" >&2
  echo "choose a new slug, or delete the old branch first: git -C '$repo' branch -D '$branch'" >&2
  exit 1
fi

git -C "$repo" worktree add "$wt" -b "$branch" >/dev/null 2>&1 \
  || { echo "could not make a worktree at $wt" >&2; exit 1; }

mkdir -p "$job/outbox"
printf '%s\n' "$brief" > "$job/brief.txt"
printf '%s\n' "$manager" > "$job/manager.txt"

# The container has no host credentials. It reaches an API through the given
# base URL. Change these if your setup is different. A job can also run with
# the host's own login when you leave CCJOB_ANTHROPIC_BASE_URL empty.
anthropic_base_url="${CCJOB_ANTHROPIC_BASE_URL:-http://host.docker.internal:15721}"
anthropic_auth_token="${CCJOB_ANTHROPIC_AUTH_TOKEN:-PROXY_MANAGED}"
anthropic_model="${CCJOB_ANTHROPIC_MODEL:-ccs-claude-opencode--deepseek-v4.1-flash}"

# The repo and the worktree keep their host paths inside the container so the
# worktree's `.git` pointer and branch refs resolve. cc-jobs is read-only; the
# job folder is writable and is the only place a report can be left.
docker run -d --name "$container" \
  --label ccjob=1 \
  --user "$(id -u):$(id -g)" \
  -w "$wt" \
  -v "$repo":"$repo" \
  -v "$wt":"$wt" \
  -v "$ccj":"$ccj":ro \
  -v "$job":"$job" \
  -e CCJOB_HOME="$ccj" \
  -e CCJOB_PROJECT="$name" -e CCJOB_SLUG="$slug" -e CCJOB_MANAGER="$manager" \
  -e CCJOB_JOB="$job" -e CCJOB_WORKDIR="$wt" \
  -e ANTHROPIC_BASE_URL="$anthropic_base_url" \
  -e ANTHROPIC_AUTH_TOKEN="$anthropic_auth_token" \
  -e ANTHROPIC_MODEL="$anthropic_model" \
  -e CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1 \
  --add-host host.docker.internal:host-gateway \
  "$image" >/dev/null

docker exec -d --user "$(id -u):$(id -g)" "$container" tmux new-session -d -s "$session" -c "$wt" \
  "$ccj/run-job-sandbox.sh '$job' '$wt' '$name' '$slug' '$manager'"

# A fresh worktree gets "trust this folder?" and the first bypass run gets a
# permissions warning. Accept each, so an autolaunched job is not parked on a
# prompt nobody sees. Bounded: at most three keypresses, nothing else typed.
(
  pressed=0
  for _ in $(seq 1 40); do
    [ "$pressed" -ge 3 ] && break
    sleep 1
    pane=$(docker exec --user "$(id -u):$(id -g)" "$container" tmux capture-pane -pt "$session" -S -25 2>/dev/null || true)
    keys=""
    case "$pane" in
      *"Bypass Permissions mode"*) keys="Down Enter" ;;
      *"❯ Yes, I trust this folder"*) keys="Enter" ;;
      *"trust this folder"*) keys="Down Enter" ;;
    esac
    if [ -n "$keys" ]; then
      # shellcheck disable=SC2086
      docker exec --user "$(id -u):$(id -g)" "$container" tmux send-keys -t "$session" $keys 2>/dev/null || true
      pressed=$((pressed + 1))
      sleep 2
    fi
  done
) >/dev/null 2>&1 &

echo "$job"
echo "container: $container"
echo "sandbox:   yes"

# Same as the host lane: put the interactive session in a real window. Opening a
# .command file is a plain document open, so it needs no automation permission.
if [ "${CCJOB_NO_WINDOW:-0}" != "1" ]; then
  docker_bin="$(command -v docker || echo docker)"
  cat > "$job/open.command" <<EOF
#!/bin/bash
exec '$docker_bin' exec -it --user $(id -u):$(id -g) '$container' tmux attach -t '$session'
EOF
  chmod +x "$job/open.command"
  open -a Terminal "$job/open.command" >/dev/null 2>&1 || true
fi
