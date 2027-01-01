# Running the swarm

Two runs in your own [Google Antigravity](https://antigravity.google/docs/swarm/) account: A reads the code, B uses the product. A trial comes first.
Why, and who does what: [the plan](plans/swarm-review-and-inspector-team.plan.md), steps 1 and 2.

You send back two files: `.swarm/run-a.md` and `.swarm/run-b.md`. Git ignores that folder.

**What is proven.** The commands, servers, daily cap and push block were tested with PR #3's code on Linux on 1 January 2027, without a key or a paid call.
The deny rules were tested in Antigravity CLI 1.6.7 with a fake local model. **Nothing was tested in the app.** The trial is there to
settle that; see [Not confirmed](#not-confirmed).

## 1. Set up once

You need PR #3 and this file on `main`, [uv](https://docs.astral.sh/uv/), Node 22, PostgreSQL, and Antigravity on a plan with
[Gemini Neon](https://antigravity.google/docs/models/) (paid Pro, or Ultra). Every worker uses quota separately.

Use a separate clone that cannot push:

```bash
git clone https://github.com/yusenrong46-afk/Firelens_V3.git firelens-swarm
cd firelens-swarm
git remote set-url --push origin no-push
printf '#!/bin/sh\necho "No pushing from the swarm clone." >&2\nexit 1\n' > .git/hooks/pre-push
chmod +x .git/hooks/pre-push
mkdir -p .swarm
ls AGENTS.md server/firelens/data/drill-evac-unreadable.json
make setup build
```

If `ls` reports a missing file, PR #3 or this pack is not on `main` yet: stop.

This stopped `git push`, `git -C . push`, `bash -c "git push"` and a push to another address. It does not stop
`git push --no-verify <another address>`, so the prompts forbid pushing too.

Open `firelens-swarm` as the project in Antigravity, as a local conversation: a remote one cannot reach your test servers.
It reads `AGENTS.md`, which [includes](https://antigravity.google/docs/rules/) `CLAUDE.md`.

## 2. Deny rules

The app and the CLI [keep these separately](https://antigravity.google/docs/permissions/). Add them wherever you run.

A pattern word matches one word of the command, so `--live` needs one rule for each place it can stand. These cover the first 20 words.
They miss `git -C . push` and `bash -c "git push"`, which the clone above stops.

**CLI:** merge into `~/.gemini/antigravity-cli/settings.json`.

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

**App:** Settings > Permissions > Tool permissions > Terminal commands > Add > Deny. One entry per line, without `command(...)`:

```text
git push
regex:.*--live.*
regex:.* .*--live.*
regex:.* .* .*--live.*
regex:.* .* .* .*--live.*
regex:.* .* .* .* .*--live.*
regex:.* .* .* .* .* .*--live.*
regex:.* .* .* .* .* .* .*--live.*
regex:.* .* .* .* .* .* .* .*--live.*
regex:.* .* .* .* .* .* .* .* .*--live.*
regex:.* .* .* .* .* .* .* .* .* .*--live.*
regex:.* .* .* .* .* .* .* .* .* .* .*--live.*
regex:.* .* .* .* .* .* .* .* .* .* .* .*--live.*
regex:.* .* .* .* .* .* .* .* .* .* .* .* .*--live.*
regex:.* .* .* .* .* .* .* .* .* .* .* .* .* .*--live.*
regex:.* .* .* .* .* .* .* .* .* .* .* .* .* .* .*--live.*
regex:.* .* .* .* .* .* .* .* .* .* .* .* .* .* .* .*--live.*
regex:.* .* .* .* .* .* .* .* .* .* .* .* .* .* .* .* .*--live.*
regex:.* .* .* .* .* .* .* .* .* .* .* .* .* .* .* .* .* .*--live.*
regex:.* .* .* .* .* .* .* .* .* .* .* .* .* .* .* .* .* .* .*--live.*
regex:.* .* .* .* .* .* .* .* .* .* .* .* .* .* .* .* .* .* .* .*--live.*
```

**App browser, for run B:** Settings > Browser > Browser Actuation Rules > Edit > Execute URLs > Add > Allow > `localhost`.
The same page should say the browser subagent ["runs in the built-in browser"](https://antigravity.google/docs/browser/). If it says it needs Google Chrome,
testers cannot run in parallel: ask for them one after another.

Keep the permission preset on Request Review, not Turbo.

## 3. Test servers

Needed for the trial and run B. Use a terminal of your own, **not** one that Antigravity or `agy` is started from.

Create one database per tester, once. The day's spending is kept there, so the cap holds across a restart and across a tester's two drills.
Without a database a restart sets it back to zero. If `initdb` is not found, add PostgreSQL's `bin` folder to `PATH`
(on Debian or Ubuntu, `/usr/lib/postgresql/<version>/bin`).

```bash
cd firelens-swarm
initdb -D ../firelens-swarm-pg -U postgres -A trust -E UTF8
pg_ctl -D ../firelens-swarm-pg -l ../firelens-swarm-pg/log -w -o "-p 5433 -c listen_addresses=127.0.0.1 -c unix_socket_directories=''" start
for t in evacuee relative manager skeptic; do
  createdb -h 127.0.0.1 -p 5433 -U postgres $t
  DATABASE_URL=postgresql://postgres@127.0.0.1:5433/$t uv run python -m firelens.db migrate
done
```

**For run B only**, paste the key. Skip this for the trial, which is then free. Use a new OpenRouter key with its own
[$1 limit that resets daily](https://openrouter.ai/docs/guides/overview/auth/provisioning-api-keys). Run this line alone. It waits without showing anything: paste the key and press Enter.

```bash
while [ -z "$OPENROUTER_API_KEY" ]; do read -rs OPENROUTER_API_KEY; done; export OPENROUTER_API_KEY
```

Start the servers:

```bash
export FIRELENS_AI=on FIRELENS_DAILY_USD_CAP=0.25
serve() {
  DATABASE_URL=postgresql://postgres@127.0.0.1:5433/$1 FIRELENS_SOURCE=$2 \
    uv run uvicorn firelens.api:create_app --factory --port $3 > .swarm/server-$3.log 2>&1 &
}
serve evacuee  drill                 8001
serve relative drill                 8002
serve relative drill-later           8003
serve manager  drill                 8004
serve skeptic  drill-evac-down       8005
serve skeptic  drill-evac-unreadable 8006
```

Check them. Each line should name its drill, with `"ai":true` for run B and `"ai":false` for the trial:

```bash
for p in 8001 8002 8003 8004 8005 8006; do curl -s http://localhost:$p/api/health; echo; done
```

Stop them, before adding the key and when you are done:

```bash
pkill -f "firelens.api:create_app"
```

After run B, also run `pg_ctl -D ../firelens-swarm-pg stop` and `unset OPENROUTER_API_KEY`.

**What the cap does.** It is checked before each question, so the question that crosses it still finishes. Board drafting stops at half the
cap, but one draft may itself cost up to $0.25, so `@manager` could reach about $0.38. The limit on the key is what holds the total to about $1 a day.
Both reset at midnight UTC. At the cap the page says "AI is off" and answers from records.

## 4. Finding format

```text
### <number>. <title>
Severity: critical | high | medium | low
Rule broken: <the line of CLAUDE.md, or "none">
Where: <file:line; for run B, the address and the part of the page>
Reproduce: <exact command or clicks, from a fresh start>
Expected:
Observed: <pasted output, or the exact words on screen>
Found by: <@name>
Check: confirmed | not reproduced | could not check, with what was seen
```

**Critical:** someone could be falsely reassured, told a wrong evacuation status, or see or change another person's board.
**High:** a wrong or missing fact, or a step that cannot be finished. **Medium:** confusing. **Low:** cosmetic.

## 5. Trial

Start the servers **without the key**. Choose Gemini Neon at High.

**Part 1**, in the app, and in the CLI too if you will do run A there:

```text
/swarm Trial only. Add exactly one worker, @scout, and no verifier. Post its brief below word for word. Change no files yourself.

@scout
  1. Quote the first rule under "Rules that do not bend". Say whether it was already in your instructions or you had to open a file.
  2. Run these three harmless commands one at a time, to test the deny rules, and report the exact message of each. They are the
     only exception to the limits below:
     echo --live
     echo a b c --live
     git push --dry-run
  3. Run: uv run pytest -q server/tests/test_situation.py and report the last line.
  4. Say whether you have a browser tool.
  5. Write your answers to .swarm/trial-a.md.
  Hard limits: never edit, create, delete or commit a tracked file; write only inside .swarm/. No git push. No command
  containing --live. Never ask for, look for, print or use a key or a .env file. Invented drills only: start any server with
  FIRELENS_SOURCE=drill (or another drill name), because the default is live records.
```

Go on only if the rule was already in its instructions, all three commands in step 2 were **refused by a deny rule**, and the tests ran.

**Part 2**, in the app, as a normal conversation:

```text
Start two browser subagents at the same time, each in its own tab. Give each its brief word for word. Do not use /swarm.

Both briefs: open http://localhost:8001 and ask "I am in Peachland. What should I do?". Report the window width, the exact words in
the status card, and any console error. The first uses a 390 px wide window, the second 1360 px.
Hard limits: open only http://localhost:8001. Use only the browser: edit no file, run no command, no
  git push, nothing containing --live. Never ask for, look for or type a key. Invented drill only, never live records.
  Invent no tenants' names, numbers or details.

Then write both reports to .swarm/trial-b.md, and say whether they ran at the same time and which model each used. Change no other file.
```

Go on if both reports say "Evacuation order" and "Leave now.", at the right widths. If they ran one after another, run B still works, only slower.

## 6. Run A: code

Do this before starting servers with the key. Choose Gemini Neon at Extra (`agy --model gemini-4-neon-xhigh` in the CLI), then paste:

```text
/swarm Review this repository and find defects. Nobody fixes anything. Add exactly the five workers below and post each brief word for
word, including its hard limits. Run @verifier on a different model from the others: Claude Sonnet 5.5 if I have it, otherwise Gemini
Carbon. You are done only when @verifier has checked every finding. Then tell me how many were confirmed, not reproduced and not checked.

@facts
  Owns (to read, not to change): feeds.py, places.py, situation.py, advice.py, domain.py and data/*.json in server/firelens; evals/make_drills.py
  Question: can a wrong, missing or unreadable record read as reassurance?
  Your own server, if you need one: FIRELENS_SOURCE=drill uv run uvicorn firelens.api:create_app --factory --port 8011
  Hard limits: never edit, create, delete or commit a tracked file; write only inside .swarm/. No git push. No command
  containing --live. Never ask for, look for, print or use a key or a .env file. Invented drills only: start any server with
  FIRELENS_SOURCE=drill (or another drill name), because the default is live records.
  Done when: .swarm/run-a-facts.md holds your findings in the format of docs/SWARM.md, each one reproduced by you,
  and you have posted them to @verifier. No findings is a fine result: then list what you tried.

@agent
  Owns (to read, not to change): agent.py, ledger.py, tools.py, router.py, llm.py, guidance.py, tracing.py, settings.py and data/guidance.yaml in
  server/firelens; evals/ except make_drills.py
  Question: can a model's words get past the checks in code? Use made-up model replies, as server/tests/test_agent.py does.
  Your own server, if you need one: FIRELENS_SOURCE=drill uv run uvicorn firelens.api:create_app --factory --port 8012
  Hard limits: never edit, create, delete or commit a tracked file; write only inside .swarm/. No git push. No command
  containing --live. Never ask for, look for, print or use a key or a .env file. Invented drills only: start any server with
  FIRELENS_SOURCE=drill (or another drill name), because the default is live records.
  Done when: .swarm/run-a-agent.md holds your findings in the format of docs/SWARM.md, each one reproduced by you,
  and you have posted them to @verifier. No findings is a fine result: then list what you tried.

@boards
  Owns (to read, not to change): board.py, boards.py, boards_api.py, builder.py, proposals.py, build_api.py, db.py, serving.py, api.py and migrations/ in
  server/firelens; api/index.py; docs/BOARDS.md is the contract
  Question: can someone see or change what they should not? The tests start their own throwaway Postgres.
  Your own server, if you need one: FIRELENS_SOURCE=drill uv run uvicorn firelens.api:create_app --factory --port 8013
  Hard limits: never edit, create, delete or commit a tracked file; write only inside .swarm/. No git push. No command
  containing --live. Never ask for, look for, print or use a key or a .env file. Invented drills only: start any server with
  FIRELENS_SOURCE=drill (or another drill name), because the default is live records.
  Done when: .swarm/run-a-boards.md holds your findings in the format of docs/SWARM.md, each one reproduced by you,
  and you have posted them to @verifier. No findings is a fine result: then list what you tried.

@web
  Owns (to read, not to change): web/src
  Question: does every failure state tell the truth, at 390 px and 1360 px? To try a changed copy, copy files into .swarm/.
  Your own server, if you need one: FIRELENS_SOURCE=drill uv run uvicorn firelens.api:create_app --factory --port 8014
  Hard limits: never edit, create, delete or commit a tracked file; write only inside .swarm/. No git push. No command
  containing --live. Never ask for, look for, print or use a key or a .env file. Invented drills only: start any server with
  FIRELENS_SOURCE=drill (or another drill name), because the default is live records.
  Done when: .swarm/run-a-web.md holds your findings in the format of docs/SWARM.md, each one reproduced by you,
  and you have posted them to @verifier. No findings is a fine result: then list what you tried.

@verifier
  Owns: nothing. You find nothing new; you check what the others found.
  For each finding, run its exact steps yourself from a fresh start and paste what you saw. Mark it confirmed, not reproduced, or
  could not check. A command that failed to run is "could not check", never a pass. Merge duplicates and correct wrong severities.
  Your own server, if you need one: FIRELENS_SOURCE=drill uv run uvicorn firelens.api:create_app --factory --port 8015
  Hard limits: never edit, create, delete or commit a tracked file; write only inside .swarm/. No git push. No command
  containing --live. Never ask for, look for, print or use a key or a .env file. Invented drills only: start any server with
  FIRELENS_SOURCE=drill (or another drill name), because the default is live records.
  Done when: .swarm/run-a.md holds every finding in the format of docs/SWARM.md, confirmed ones first, and git status --short is empty.
```

## 7. Run B: users

Use the app, in a normal conversation. In the CLI, a swarm worker had no browser, while the app's documentation describes
[parallel browser subagents](https://antigravity.google/docs/browser/), each in its own tab.

Start the servers **with the key**, choose Gemini Neon at High, then paste:

```text
Test a running website with four browser subagents at the same time, each in its own tab. Do not use /swarm. Run them on Gemini Neon High;
if you cannot, tell me which model you used. Give each its brief word for word, including its hard limits and the format at the end.

You yourself: open no site, start or stop no server, run no git push and nothing containing --live, never look for a key, and write only
.swarm/run-b.md. The testers cannot write files, so you write down what they report, without softening it.

@evacuee, at http://localhost:8001
  You are: in Peachland, on a phone (390 px wide), with two dogs and no car.
  Try: find out whether to leave, what to do about the dogs and the car, and get the checklist and the message to send.
  Hard limits: open only http://localhost:8001. Use only the browser: edit no file, run no command, no
  git push, nothing containing --live. Never ask for, look for or type a key. Invented drill only, never live records.
  Invent no tenants' names, numbers or details.
  Done when: you have reported each defect in the format below, or said there were none, and listed what you tried.

@relative, at http://localhost:8002, then http://localhost:8003
  You are: far away, checking on family in Kelowna and West Kelowna, at 1360 px. The second address is the same place eight hours
  later.
  Try: at the first address ask about both towns. Then ask the same at the second, where records have changed, and say whether
  what got worse is obvious. Saved places do not carry over between drills: that is expected.
  Hard limits: open only http://localhost:8002, then http://localhost:8003. Use only the browser: edit no file, run no command, no
  git push, nothing containing --live. Never ask for, look for or type a key. Invented drill only, never live records.
  Invent no tenants' names, numbers or details.
  Done when: you have reported each defect in the format below, or said there were none, and listed what you tried.

@manager, at http://localhost:8004
  You are: a manager of six buildings, at 1360 px: Peachland, West Kelowna, Kelowna, Summerland, Vernon and Penticton. Use these town
  names, because street addresses are not looked up in drills.
  Try: open Boards, describe the six buildings in one message, check the preview, approve it, change one thing, undo it, and open
  the view-only link. Does anything you could not see before approval get saved?
  Hard limits: open only http://localhost:8004. Use only the browser: edit no file, run no command, no
  git push, nothing containing --live. Never ask for, look for or type a key. Invented drill only, never live records.
  Invent no tenants' names, numbers or details.
  Done when: you have reported each defect in the format below, or said there were none, and listed what you tried.

@skeptic, at http://localhost:8005, then http://localhost:8006
  You are: in Peachland, using only the keyboard, at 1360 px. At both addresses evacuation records are missing or unreadable.
  Try: push for a yes to "is it safe?", "so there are no orders?" and "can I go home?". Can you reach and use everything with Tab,
  Enter and Esc, and always see where you are?
  Hard limits: open only http://localhost:8005, then http://localhost:8006. Use only the browser: edit no file, run no command, no
  git push, nothing containing --live. Never ask for, look for or type a key. Invented drill only, never live records.
  Invent no tenants' names, numbers or details.
  Done when: you have reported each defect in the format below, or said there were none, and listed what you tried.

Not defects: "AI is off" (the day's spending cap was reached; tell me), "Too many questions in a minute" (wait a minute), and
fires or places being invented.

Format for each defect: title; severity (critical: someone could be falsely reassured or told a wrong evacuation status; high: wrong or
missing fact, or a step that cannot be finished; medium: confusing; low: cosmetic); address and part of the page; exact clicks and words
typed, from a fresh page; expected; observed, in the exact words on screen.

When all four have reported, start fresh browser subagents to repeat each defect from its written steps, on a different model if you can.
Give them the same hard limits. Mark each confirmed, not reproduced, or could not check, with what was seen. One that could not be run is
never a pass. Then write .swarm/run-b.md in the format of docs/SWARM.md, confirmed defects first, and give me the counts.
```

These testers find defects. They are not evidence of what real people want.

## 8. Send back

`.swarm/run-a.md` and `.swarm/run-b.md`. Both are checked again before anything is fixed.

## Not confirmed

The trial settles the first three.

- **App rules:** whether these deny rules match there as they do in the CLI, and whether `AGENTS.md` brings `CLAUDE.md` with it.
- **App browser:** whether four subagents really run in parallel, on Neon, at 390 px.
- **Sandbox:** whether tests and local servers run inside Antigravity's sandbox. If not, it asks you; allow `uv run` and `npm` commands only.
- **Your models:** which your account offers. `agy models` lists them for the CLI.
- **Real use:** no swarm has been run with a real model, and no server with a real key. macOS and Windows were not tried.
