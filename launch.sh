#!/bin/bash
# Launch one Claude Code job (headless, bypass permissions) in its own tmux
# session, on its own branch and copy of the project.
#
#   launch.sh <project> <slug> "<brief>"
#
# <project> is a folder name under ~/projects, ~ or ~/Work, or an absolute path.
# <slug>    short lowercase name, letters/digits/dashes; one running job per slug.
#
# Reports back to the webhook in hooks/<project>.env if it exists, otherwise to
# the shared .webhook. Prints the job folder.
set -euo pipefail

CCJ="${CCJOB_HOME:-$(cd "$(dirname "$0")" && pwd)}"
project="${1:?usage: launch.sh <project> <slug> \"<brief>\"}"
slug="${2:?usage: launch.sh <project> <slug> \"<brief>\"}"
brief="${3:?usage: launch.sh <project> <slug> \"<brief>\"}"

case "$slug" in
  *[!a-z0-9-]*) echo "slug must be lowercase letters, digits and dashes" >&2; exit 2 ;;
esac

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
job="$CCJ/runs/${name}-${slug}-${ts}"
branch_prefix="${CCJOB_BRANCH_PREFIX:-ai-office}"
branch="${branch_prefix}/${date_str}-${slug}"
if [ -d /private/tmp ]; then default_wt_root=/private/tmp; else default_wt_root=/tmp; fi
wt_root="${CCJOB_WORKTREE_ROOT:-$default_wt_root}"
wt="$wt_root/ccjob-${name}-${slug}"

mkdir -p "$job"
printf '%s\n' "$brief" > "$job/brief.txt"

if tmux has-session -t "job-${name}-${slug}" 2>/dev/null; then
  echo "a job with this name is already running: job-${name}-${slug}" >&2
  exit 1
fi

if [ -d "$repo/.git" ]; then
  if [ ! -d "$wt" ]; then
    git -C "$repo" worktree add "$wt" -b "$branch" >/dev/null 2>&1 \
      || git -C "$repo" worktree add "$wt" "$branch" >/dev/null 2>&1 \
      || { echo "could not make a worktree at $wt" >&2; exit 1; }
  fi
  workdir="$wt"
elif [ "${CCJOB_ALLOW_INPLACE:-0}" = "1" ]; then
  # Not a git repo, and the caller accepts running in place: no branch, no copy.
  workdir="$repo"
else
  # A job runs with permissions bypassed. Running it straight in your own
  # folder with no branch and no copy is not worth the risk.
  echo "$repo is not a git repo: a job there would run in place with no isolation." >&2
  echo "Point at the repo inside it, or set CCJOB_ALLOW_INPLACE=1 if that is really what you want." >&2
  exit 1
fi

tmux new-session -d -s "job-${name}-${slug}" "$CCJ/run-job-live.sh '$job' '$workdir' '$name' '$slug'"
echo "$job"
