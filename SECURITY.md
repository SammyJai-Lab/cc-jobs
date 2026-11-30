# Security

## The main risk

cc-jobs starts Claude Code with `--dangerously-skip-permissions`. A job can run any command that your user can run.

Use a git worktree and a branch for each job. The `bin/git` wrapper blocks `git push`, but it is not a full sandbox.

Use `launch-sandbox.sh` when you need stronger isolation. The sandbox has no home directory, no SSH keys, and no Docker socket.

## Secrets

The webhook URL and token live in hook files:

- `hooks/managers/<manager>.env`
- `hooks/<project>.env`
- `.webhook`

The `.gitignore` file excludes these files. Check your change before you commit:

```bash
git diff --cached
```

Do not put a token in the source code, a screenshot, or a test.

## Report a problem

Use a private security advisory on GitHub. Do not open a public issue.
