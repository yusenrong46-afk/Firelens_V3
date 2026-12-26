# Rules for a coding agent on one work package

Read `CLAUDE.md`, `README.md` and `docs/BOARDS.md` first. They bind you.

- Work only in your own worktree and only in the files your brief says you own. If the job truly needs another
  file, make the smallest change and say so in your report.
- Never edit `advice.py`, `CLAUDE.md`, `docs/`, or the `expect:` part of any case in `evals/cases.yaml`.
- No paid model calls, no `--live`, no push, no deploy, no new dependency. Never print or log a key or token.
- Setup in a fresh worktree: `uv sync --extra dev`, and `npm --prefix web ci` if you touch `web/`.
- Match the code around you: small modules, plain functions, a docstring that says why, no speculative options.
- Never weaken, skip or delete a test to get green. If a test is wrong, say so in your report.
- Before you finish: `uv run ruff check .`, `uv run mypy`, `uv run pytest -q`, `uv run python -m evals.run`, and for
  `web/` also `npm --prefix web test` and `npm --prefix web run build`. Then commit on your branch.
- Report: branch and commit, what you built, exact check results, anything that fails or was not tested,
  decisions you made that the brief did not cover, and any place you think the brief is wrong.
