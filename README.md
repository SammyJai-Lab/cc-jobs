# cc-jobs

**Run Claude Code jobs in isolated git worktrees. Watch them in tmux. Get a report when each job ends.**

<p align="center">
  <img alt="Built for Claude Code" src="https://img.shields.io/badge/built_for-Claude_Code-6B4FBB">
  <img alt="Bash" src="https://img.shields.io/badge/shell-Bash-4EAA25?logo=gnubash&logoColor=white">
  <img alt="Docker" src="https://img.shields.io/badge/sandbox-Docker-2496ED?logo=docker&logoColor=white">
  <img alt="Platform: macOS and Linux" src="https://img.shields.io/badge/platform-macOS_%7C_Linux-lightgrey">
  <img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-3DA639">
  <img alt="Version 1.0.0" src="https://img.shields.io/badge/version-1.0.0-blue">
  <img alt="Pull requests welcome" src="https://img.shields.io/badge/PRs-welcome-brightgreen">
</p>

<p align="center">
  <img src="docs/screenshots/launch.png" alt="A cc-jobs session in a terminal" width="900">
  <br>
  <em>Example output. Names and paths are illustrative.</em>
</p>

`cc-jobs` is a small job runner for Claude Code. A job is one Claude Code session that works on one task.

Each job gets its own git worktree, branch, and job folder. A git wrapper blocks `git push` inside the job. A report goes to your webhook when the job stops.

## Words used in this document

- **Job:** one Claude Code session and its files.
- **Brief:** the task text that you give to a job.
- **Worktree:** a second working folder for one branch of a repository.
- **Manager:** the name that selects the report webhook.
- **Webhook:** an HTTP endpoint that receives a JSON POST.
- **Socket:** the name that `tmux -L` uses to select a tmux server.

## What it does

- **Isolation.** Each job gets a git worktree on a new branch. Your main copy stays clean.
- **No push.** A small `git` wrapper blocks `git push`, `--force`, and `--force-with-lease`.
- **Watch or leave it.** A job runs in tmux. Attach when you want. The job does not need you.
- **Reports.** A hook sends the status, the diff, the recent commits, and `SUMMARY.md`.
- **Sandbox option.** Run the job in a disposable Docker container. The container has no home directory and no SSH keys.

## How it works

<p align="center">
  <img src="docs/screenshots/architecture.png" alt="cc-jobs architecture" width="900">
</p>

1. You give a project, a slug, and a brief to a launch script.
2. The script makes a worktree on a new branch.
3. tmux starts Claude Code with permissions bypassed.
4. Claude Code reads the brief and does the task.
5. A hook sends a report to the manager webhook.

## Requirements

| Tool | Use |
|---|---|
| Claude Code CLI | Runs the job. |
| git | Makes the worktree and the branch. |
| tmux | Holds the job window. |
| Python 3 | Runs the report hooks and `ccj`. |
| curl | Sends the headless report. |
| Docker | Optional. Runs the sandbox mode. |

The host scripts work on macOS and Linux. On macOS, the interactive modes open a Terminal window. Set `CCJOB_NO_WINDOW=1` to keep the session detached.

## Install

```bash
git clone https://github.com/SammyJai-Lab/cc-jobs.git
cd cc-jobs
chmod +x ./*.sh bin/*
ln -s "$PWD/bin/ccj" ~/.local/bin/ccj
```

Put `~/.local/bin` in your `PATH` to run `ccj` from any folder. If a `ccj` file already exists in `~/.local/bin`, move it first.

Build the sandbox image when you want sandbox mode:

```bash
docker build -t cc-job:1 sandbox
```

## Configure reports

A job looks for a webhook in this order:

1. `hooks/managers/<manager>.env`
2. `hooks/<project>.env`
3. `.webhook`

Copy an example file and add your endpoint:

```bash
cp examples/manager.env.example hooks/managers/ops.env
```

The file holds two values:

```bash
CCJOB_WEBHOOK_URL="https://example.com/hooks/replace/me"
CCJOB_WEBHOOK_BEARER="replace-me"
```

Do not commit hook files. `.gitignore` excludes every `*.env` file.

If no hook file exists, the job still runs. It does not send a report.

## Quick start

Start an interactive job:

```bash
./launch-ui.sh demo fix-tabs "Fix the tab order. Run the tests." Ops
```

The script prints the job folder and the tmux session name. Attach to the session:

```bash
tmux attach -t job-demo-fix-tabs
```

Start a headless job:

```bash
./launch.sh demo fix-tabs "Fix the tab order. Run the tests."
```

Start a sandboxed job:

```bash
./launch-sandbox.sh demo fix-tabs "Fix the tab order. Run the tests." Ops
./attach.sh demo-fix-tabs
```

`<project>` can be an absolute path, `~/projects/<name>`, `~/<name>`, or `~/Work/<name>`.

The `[manager]` value routes the report. The default is `Ops`.

## Manage tmux sessions

`ccj` is an interactive session manager. It lists every tmux session on the host. The list includes cc-jobs jobs and sessions that cc-jobs did not start.

<p align="center">
  <img src="docs/screenshots/ccj.png" alt="The ccj session manager" width="1000">
  <br>
  <em>Example output. Names and paths are illustrative.</em>
</p>

Run `ccj` in a terminal:

```bash
ccj
```

The columns show the name, the job, the manager, the state, the window count, the age, and the path. The header shows the session count, the job count, and the auto-refresh state. The current session has the `cur` mark. The detail panel shows the job folder, the brief, the status, the manager, the worktree, and `SUMMARY.md`.

| Key | Action |
|---|---|
| `Up` / `Down`, `j` / `k` | Move the cursor. |
| `Enter` | Attach to the session. |
| `e` | Open the edit menu. |
| `r` | Rename the session. |
| `x` | Close the selected session. |
| `X` | Open the close menu. |
| `Space` | Tick or untick a session in the close menu. |
| `a` / `n` | Tick all or no sessions in the close menu. |
| `Enter` | Close the ticked sessions. |
| `/` | Filter the list by name, path, or job. |
| `R` | Refresh the list now. |
| `A` | Turn auto refresh on or off. |
| `?` | Show the key help. |
| `q` | Quit. |

### Close several sessions

Press `X` to open the close menu. The menu lists every session. It does not hide jobs, attached sessions, or the current session.

<p align="center">
  <img src="docs/screenshots/ccj-close.png" alt="The ccj close menu" width="1000">
  <br>
  <em>Example output. Names and paths are illustrative.</em>
</p>

Tick the sessions that you want to close. Press `Enter` to review the count. Press `y` to confirm.

If you tick the session that runs `ccj`, the menu shows a warning. Type `yes` to confirm. `ccj` closes that session last.

### Edit job files

Press `e` to open the edit menu. The menu lists the job files that exist:

- `brief.txt`
- `prompt.txt`
- `SUMMARY.md`
- `manager.txt`
- `status.txt`
- `live.log`
- `error.log`
- `result.json`
- `payload.json`

`ccj` uses `$EDITOR` for text files. The default is `vi`. It uses `$PAGER` for logs. The default is `less`.

A plain session has no job folder. The menu shows a message for that session.

### Rename a session

Press `r` in the UI, or run `ccj rename <old> <new>`. The name can have letters, digits, `_`, and `-`. A name cannot start with `-`.

`ccj` warns before it renames a `job-*` session. The launch and attach scripts expect the standard name. The job details stay visible because `ccj` also finds the job by the worktree path.

### Plain output

```bash
ccj list
ccj jobs
ccj --json
```

`ccj list` shows every session. `ccj jobs` shows the job sessions only. `ccj --json` writes machine-readable data.

## Commands

| Command | Purpose |
|---|---|
| `./launch.sh <project> <slug> "<brief>"` | Start a headless job. |
| `./launch-ui.sh <project> <slug> "<brief>" [manager]` | Start an interactive job in tmux. |
| `./launch-sandbox.sh <project> <slug> "<brief>" [manager]` | Start an interactive job in Docker. |
| `./attach.sh <project>-<slug>` | Attach to a sandbox window. |
| `./attach.sh --list` | List the sandbox containers. |
| `./sandbox.sh list` | List the sandbox containers. |
| `./sandbox.sh pane <project>-<slug>` | Read the last lines of a sandbox window. |
| `./sandbox.sh send <project>-<slug> "text"` | Type a line into a sandbox window. |
| `./sandbox.sh kill <project>-<slug>` | Remove a sandbox container. |
| `python3 bin/post-outbox.py` | Post the reports that sandboxes left. |
| `ccj` | Open the interactive session manager. |
| `ccj list [--json]` | List all tmux sessions. |
| `ccj jobs [--json]` | List the job sessions only. |
| `ccj rename <old> <new> [--yes]` | Rename one session. |
| `ccj close <name>` | Close one session. |
| `ccj clean [--dry-run]` | Close the finished job sessions. |

## Job folder

<p align="center">
  <img src="docs/screenshots/report.png" alt="A cc-jobs report" width="900">
  <br>
  <em>Example report. Names and paths are illustrative.</em>
</p>

Each job writes to `runs/<project>-<slug>-<time>/`:

```
runs/demo-fix-tabs-20261130-142501/
├── brief.txt       the text you gave
├── prompt.txt      the brief plus the standing instructions
├── settings.json   the Stop hook for this install
├── live.log        the streamed steps
├── result.json     the final Claude Code result
├── payload.json    the report body
├── error.log       the error output
└── status.txt      finished or failed
```

The exact files depend on the mode. The interactive modes also write `manager.txt` and `open.command`. The sandbox mode also writes `outbox/`.

The job also writes `SUMMARY.md` at the top of the worktree. The report includes this file.

## Safety model

This tool starts Claude Code with `--dangerously-skip-permissions`. Treat every job as code that can run anything you can run.

The tool gives these protections:

- A git worktree and a branch for each job.
- A `git` wrapper that blocks `push`, `--force`, and `--force-with-lease`.
- Standing instructions that tell the job not to merge, tag, release, or deploy.
- An optional Docker sandbox with no home directory, no SSH keys, and no Docker socket.

The tool does not give full isolation. The `git` wrapper is a guard, not a jail. Use the sandbox mode when you need stronger isolation. Review the branch before you merge it.

## Sandbox mode

<p align="center">
  <img src="docs/screenshots/sandbox.png" alt="Sandbox commands in a terminal" width="900">
  <br>
  <em>Example output. Names and paths are illustrative.</em>
</p>

The sandbox is a throwaway container. It can reach three paths:

- The target repository.
- The worktree.
- The job folder.

The `cc-jobs` folder is read-only inside the container.

A sandboxed job cannot send a report directly. It writes the report to `<job>/outbox/`. Run this command on the host to post the reports:

```bash
python3 bin/post-outbox.py
```

Add the command to cron, or run it after a job.

The container needs an API endpoint and a model. Set these values if the defaults do not fit your setup:

```bash
export CCJOB_ANTHROPIC_BASE_URL="http://host.docker.internal:15721"
export CCJOB_ANTHROPIC_AUTH_TOKEN="your-token"
export CCJOB_ANTHROPIC_MODEL="claude-sonnet-5-5"
```

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `CCJOB_HOME` | the script folder | The cc-jobs folder. |
| `CCJOB_IMAGE` | `cc-job:1` | The Docker image for sandbox mode. |
| `CCJOB_BRANCH_PREFIX` | `ai-office` | The prefix of the job branch. |
| `CCJOB_WORKTREE_ROOT` | `/private/tmp` or `/tmp` | The parent folder of the worktrees. |
| `CCJOB_NO_WINDOW` | `0` | Set to `1` to keep tmux detached. |
| `CCJOB_ALLOW_INPLACE` | `0` | Set to `1` to run in a folder with no git. This is not safe. |
| `CCJOB_NO_POST` | not set | Set to `1` to skip the webhook in headless mode. |
| `CCJOB_ANTHROPIC_BASE_URL` | local proxy | The API base URL for the sandbox. |
| `CCJOB_ANTHROPIC_AUTH_TOKEN` | `PROXY_MANAGED` | The API token for the sandbox. |
| `CCJOB_ANTHROPIC_MODEL` | local model | The model for the sandbox. |
| `CCJ_TMUX_SOCKET` | the default server | The tmux socket for `ccj`. |

## Reports

The interactive modes use `bin/hook-report.py`. The report body has these fields:

```json
{
  "text": "Job fix-tabs (demo): finished (exit 0)",
  "project": "demo",
  "job": "fix-tabs",
  "manager": "Ops",
  "at": "2026-11-30T14:25:01+00:00"
}
```

The headless modes send `project`, `job`, `status`, and `message`. The field name is `message`, not `text`.

The receiver must accept a JSON POST. The `Authorization: Bearer <token>` header is optional.

The Stop hook sends an update after each turn. The end hook sends the final status, the diff, the commits, and `SUMMARY.md`.

## Limits

- One job per project and slug at a time.
- macOS clears `/private/tmp` on reboot. Set `CCJOB_WORKTREE_ROOT` to keep the worktrees in a different folder.
- The host posts sandbox reports only when you run `bin/post-outbox.py`.
- The report format is simple. There is no retry queue on the host.
- A job can stop for a decision. It writes the question to `SUMMARY.md`.
- `ccj` shows one tmux server: the default server, or the server in `CCJ_TMUX_SOCKET`.
- Sandbox sessions run inside Docker. `ccj` does not show them.
- A renamed job session keeps its job details only when its pane is in the `ccjob-*` worktree.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Use a small change for each pull request.

## License

MIT. See [LICENSE](LICENSE).

## Language

This README follows ASD-STE100 Simplified Technical English.
