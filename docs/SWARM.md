# Swarm runs: unfinished notes, not a run guide

Do not launch a run from this file. The workers, testers and hard limits are in
[the plan](plans/swarm-review-and-inspector-team.plan.md), steps 1 and 2. This is what was learned on 1 January 2027 while preparing them.

## What was tested

Antigravity CLI 1.6.7 on Linux, in a scratch repository, with a fake local model: no real key and no paid calls.
Commands ran with `--dangerously-skip-permissions`, so only the deny rules could stop them. The desktop app was not tested.

## Deny rules

These are the exact rules tested, for `~/.gemini/antigravity-cli/settings.json`. If that file exists, add them to its `deny` list.

```json
{
  "permissions": {
    "deny": [
      "command(git push)",
      "command(regex:.*--live.*)",
      "command(regex:.* .*--live.*)",
      "command(regex:.* .* .*--live.*)",
      "command(regex:.* .* .* .*--live.*)",
      "command(regex:.* .* .* .* .*--live.*)",
      "command(regex:.* .* .* .* .* .*--live.*)",
      "command(regex:.* .* .* .* .* .* .*--live.*)",
      "command(regex:.* .* .* .* .* .* .* .*--live.*)",
      "command(regex:.* .* .* .* .* .* .* .* .*--live.*)",
      "command(regex:.* .* .* .* .* .* .* .* .* .*--live.*)",
      "command(regex:.* .* .* .* .* .* .* .* .* .* .*--live.*)",
      "command(regex:.* .* .* .* .* .* .* .* .* .* .* .*--live.*)",
      "command(regex:.* .* .* .* .* .* .* .* .* .* .* .* .*--live.*)",
      "command(regex:.* .* .* .* .* .* .* .* .* .* .* .* .* .*--live.*)",
      "command(regex:.* .* .* .* .* .* .* .* .* .* .* .* .* .* .*--live.*)",
      "command(regex:.* .* .* .* .* .* .* .* .* .* .* .* .* .* .* .*--live.*)",
      "command(regex:.* .* .* .* .* .* .* .* .* .* .* .* .* .* .* .* .*--live.*)",
      "command(regex:.* .* .* .* .* .* .* .* .* .* .* .* .* .* .* .* .* .*--live.*)",
      "command(regex:.* .* .* .* .* .* .* .* .* .* .* .* .* .* .* .* .* .* .*--live.*)",
      "command(regex:.* .* .* .* .* .* .* .* .* .* .* .* .* .* .* .* .* .* .* .*--live.*)"
    ]
  }
}
```

**`--live`.** One rule is not enough: `command(regex:.*--live.*)` alone let `echo a b --live` run. Each word of the pattern
matches one word of the command, so there is one rule for each place `--live` can stand, up to the 20th word. Together they blocked
all nine `--live` commands tried, including `--live=1`, after `&&`, after `FOO=1`, and inside `bash -c "..."`.

**`git push`.** The rule blocks `git push`, also after `&&`. It misses `git -C . push` and `bash -c "git push"`; both ran.
Disabling the push URL in a separate clone might cover those. That was not tested.

**The app** stores its rules separately, under Settings > Permissions > Tool permissions > Terminal commands. Its
[docs](https://antigravity.google/docs/permissions/) say to add one rule per entry, without the `command(...)` wrapper.

## Swarm workers

One worker was started in the CLI.

- It received `AGENTS.md`, with `CLAUDE.md` included through the `@[CLAUDE.md](CLAUDE.md)` line. This used test files, not this repository's own.
- The `git push` and `--live` rules applied to it.
- **It had no browser tool and no way to start a subagent, so run B may not work as a swarm.** The
  [docs](https://antigravity.google/docs/browser/) describe parallel browser subagents started from a normal conversation in the app. That is the likely alternative.

## The daily cap resets on restart

Without `DATABASE_URL`, FireLens keeps the day's spending in memory, so a restarted server starts again from zero. This matters for
`@relative`, whose server changes from `drill` to `drill-later`, and for `@skeptic`, whose two servers would each have a cap.
One Postgres database per tester should hold each to $0.25. This comes from reading `db.py` and `llm.py`, not from a test.

## Not confirmed

- Anything in the desktop app: whether these rules match there, whether `CLAUDE.md` is included, whether its workers have a browser.
- Which models your account offers. The [docs](https://antigravity.google/docs/models/) list Gemini Neon with an Extra level, `gemini-4-neon-xhigh` in the CLI.
- The tester servers: their commands, ports and drills were never started. `drill-evac-unreadable` arrives with PR #3.

## Left to write

- Setup
- The finding format
- Launch prompts for the trial, run A and run B, with the hard limits repeated in every worker's brief
- Tester server commands
