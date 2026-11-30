# Fix the settings tab order

You work in an isolated copy of the demo app. The branch is
`ai-office/<date>-settings-tabs`. The worktree is already open.

## Rules

- Do not push, merge, or change `main`.
- Do not install new packages.
- Do not start another Claude Code session.
- Run the tests before you report.

## Task

1. Open `src/settings/Tabs.tsx`.
2. Change the tab order to General, Audio, Video, Advanced.
3. Add a unit test for the new order.

## Verify

- `npm test` passes.
- `npm run typecheck` passes.

## Report

Write `SUMMARY.md` at the top of the worktree. Include:

- The branch and the commit.
- The files you changed.
- The test result.
- Anything you could not do.
