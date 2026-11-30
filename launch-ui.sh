#!/bin/bash
# Launch one interactive Claude Code job in its own visible tmux session, on its
# own branch and copy of the project. The session runs in the real UI so you
# can `tmux attach` and watch or type at any time.
#
#   launch-ui.sh <project> <slug> "<brief>" [manager]
#
# <project> is a folder name under ~/projects, ~ or ~/Work, or an absolute path.
# <slug>    short lowercase name, letters/digits/dashes; one running job per slug.
# [manager] Studio | Money | Ops  (default: Ops)
#
# Reports go to hooks/managers/<manager>.env when it exists, otherwise
# hooks/<project>.env, otherwise the shared .webhook. Prints the job folder.
set -euo pipefail

CCJ="${CCJOB_HOME:-$(cd "$(dirname "$0")" && pwd)}"
project="${1:?usage: launch-ui.sh <project> <slug> \"<brief>\" [manager]}"
slug="${2:?usage: launch-ui.sh <project> <slug> \"<brief>\" [manager]}"
brief="${3:?usage: launch-ui.sh <project> <slug> \"<brief>\" [manager]}"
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
job="$CCJ/runs/${name}-${slug}-${ts}"
branch_prefix="${CCJOB_BRANCH_PREFIX:-ai-office}"
branch="${branch_prefix}/${date_str}-${slug}"
if [ -d /private/tmp ]; then default_wt_root=/private/tmp; else default_wt_root=/tmp; fi
wt_root="${CCJOB_WORKTREE_ROOT:-$default_wt_root}"
wt="$wt_root/ccjob-${name}-${slug}"

mkdir -p "$job"
printf '%s\n' "$brief" > "$job/brief.txt"
printf '%s\n' "$manager" > "$job/manager.txt"

if tmux has-session -t "job-${name}-${slug}" 2>/dev/null; then
  pane_cmd=$(tmux display-message -p -t "job-${name}-${slug}" '#{pane_current_command}' 2>/dev/null || true)
  case "$pane_cmd" in
    bash|zsh|sh)
      echo "a finished job window with this name is still open: job-${name}-${slug}" >&2
      echo "read it, then close it: tmux kill-session -t job-${name}-${slug}" >&2
      echo "or choose a new slug" >&2
      ;;
    *)
      echo "a job with this name is already running: job-${name}-${slug}" >&2
      ;;
  esac
  exit 1
fi

if [ -d "$repo/.git" ]; then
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
  workdir="$wt"
elif [ "${CCJOB_ALLOW_INPLACE:-0}" = "1" ]; then
  workdir="$repo"
else
  echo "$repo is not a git repo: a job there would run in place with no isolation." >&2
  echo "Point at the repo inside it, or set CCJOB_ALLOW_INPLACE=1 if that is really what you want." >&2
  exit 1
fi

tmux new-session -d -s "job-${name}-${slug}" -c "$workdir" \
  "$CCJ/run-job-ui.sh '$job' '$workdir' '$name' '$slug' '$manager'"

# Startup dialogs: "trust this folder?" on a fresh worktree, and the first-run
# bypass-permissions warning. Accept each, so an autolaunched job is not parked
# on a prompt nobody sees. Bounded: at most three keypresses, nothing else typed.
(
  pressed=0
  for _ in $(seq 1 40); do
    [ "$pressed" -ge 3 ] && break
    sleep 1
    pane=$(tmux capture-pane -pt "job-${name}-${slug}" -S -25 2>/dev/null || true)
    keys=""
    case "$pane" in
      *"Bypass Permissions mode"*) keys="Down Enter" ;;
      *"❯ Yes, I trust this folder"*) keys="Enter" ;;
      *"trust this folder"*) keys="Down Enter" ;;
    esac
    if [ -n "$keys" ]; then
      # shellcheck disable=SC2086
      tmux send-keys -t "job-${name}-${slug}" $keys 2>/dev/null || true
      pressed=$((pressed + 1))
      sleep 2
    fi
  done
) >/dev/null 2>&1 &

echo "$job"
echo "tmux: job-${name}-${slug}"
echo "attach: tmux attach -t job-${name}-${slug}"

# The session is interactive, but tmux starts it detached, so nothing appears on
# screen until someone attaches. Open a Terminal window on it as well. Opening a
# .command file is a plain document open, not AppleScript automation, so it needs
# no permission prompt. CCJOB_NO_WINDOW=1 keeps it detached.
if [ "${CCJOB_NO_WINDOW:-0}" != "1" ]; then
  tmux_bin="$(command -v tmux || echo tmux)"
  cat > "$job/open.command" <<EOF
#!/bin/bash
exec '$tmux_bin' attach -t 'job-${name}-${slug}'
EOF
  chmod +x "$job/open.command"
  open -a Terminal "$job/open.command" >/dev/null 2>&1 || true
fi
