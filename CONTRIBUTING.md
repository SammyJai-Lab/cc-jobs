# Contributing

Thank you for your help.

## Before you start

1. Open an issue. Describe the problem and the expected result.
2. Fork the repository. Make a branch from `main`.

## Make a change

1. Keep the change small. One change per pull request.
2. Do not add a new dependency without a reason in the issue.
3. Do not commit a `.env` file or a webhook token.
4. Run the checks:

```bash
bash -n ./*.sh
python3 -m py_compile bin/*.py lib/*.py bin/ccj
python3 -m unittest discover -s tests -v
```

5. Test the change on a real git repository. Use a test project, not your main work.

## Write the pull request

1. Write the title and the body in ASD-STE100 Simplified Technical English.
2. Use short sentences. Use the active voice.
3. Say what you changed, why you changed it, and how you tested it.
4. Link the issue.

## Code style

- Bash: use `set -u` in runner scripts. Use `set -euo pipefail` in launch scripts.
- Python: use the standard library only.
- Keep the report format compatible with the existing hooks.

## Security

Do not report a security problem in a public issue. Use a private security advisory on GitHub.
