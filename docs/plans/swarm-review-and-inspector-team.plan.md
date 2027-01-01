---
name: Swarm review and inspector team
overview: 'Fix the open review finding on PR #3, prepare Antigravity Swarm runs that you launch, turn their confirmed findings into a product brief, then build a Nano and Flash team that inspects FireLens and suggests next steps, benchmarked against one model and against human review.'
todos:
  - id: fix-pr3-refresh
    content: 'Show a newly found order, alert or unknown when earlier places are refreshed; add tests and a dev case; push to PR #3 and resolve the review thread'
    status: pending
  - id: swarm-pack
    content: 'Add AGENTS.md and docs/SWARM.md with setup, permissions, finding format and launch prompts; ignore .swarm/; open a PR'
    status: pending
  - id: user-runs-swarm
    content: 'User merges PR #3, runs a one-worker trial, then run A (code) and run B (users), and shares the findings files'
    status: pending
  - id: triage-findings
    content: 'Reproduce the swarm''s findings and fix the confirmed high-severity ones, each with a failing test first'
    status: pending
  - id: product-brief
    content: Write docs/PRODUCT.md with at most five evidence-backed bets for the user to choose from
    status: pending
  - id: planted-bugs
    content: 'Create 12 planted bugs (6 tuning, 6 held out) and the code-owned checks that judge a probe'
    status: pending
  - id: inspector
    content: 'Build evals/probe.py with a Flash guide and Nano probers, run through evals.run --probe on drills only'
    status: pending
  - id: suggestions
    content: 'Add fixed-wording suggestions to advice.py, selection in suggest.py, and the labelled UI'
    status: pending
  - id: design-critique
    content: 'Prepare run C for the user: read-only swarm critique of the benchmark before the paid run'
    status: pending
  - id: benchmark
    content: 'Run the four-arm benchmark within the $6 cap, collect the user''s blind ratings, apply the preset rule and report in the README'
    status: pending
isProject: false
---
# Swarm review, product brief and a self-inspecting agent team

## Is it a good idea?

**Yes for parts 1 and 2, with changes to parts 3 and 4.**

| Your part | Verdict | Change |
|---|---|---|
| 1. Inspect the code | Good fit | Split by module. A finding counts only if someone else can reproduce it. Narrow briefs replace "best engineer in the world". |
| 2. Test as users | Good fit | Each tester gets its own server and drill. They find defects, but they are not evidence of what real people want. |
| 3. Product team | Not a swarm job | It depends on parts 1 and 2, so it runs afterwards as one conversation. |
| 4. Nano team with a Flash guide | Worth building as an experiment | Keep it out of the answer path. Compare it with one Flash at equal spend, and ship it only if it wins. |

Why part 4 is an experiment: a [2026 study of 260 agent setups](https://www.nature.com/articles/s42256-026-01268-y.pdf) found that adding agents gave zero or negative gains once a single agent passed about 45% of a task. FireLens already passes 112 of 114 tuning attempts. Bug finding and suggestions have no measured baseline yet, so a team might help there.

### What to know about Swarm

- It is in preview, and each worker uses quota separately. Gemini Neon needs a paid plan (Pro or Ultra).
- **It ignores `CLAUDE.md`.** It reads `AGENTS.md`, which this repo does not have, so your safety rules would not reach the workers.
- It cannot load saved agent roles as workers ([open request](https://github.com/google-antigravity/antigravity-cli/issues/2345)), so roles go in the launch prompt.
- One user reported that coordinators dropped "do not touch" limits from briefs, and that a low-quota worker reported a failure as a pass ([report](https://github.com/google-antigravity/antigravity-cli/issues/2255)). The prompts repeat the limits, and the verifier reruns everything.

I cannot launch Swarm from here. You run it in your account, and I prepare the runs and act on the results.

## Step 0. Fix PR #3 before merging

The automated review found a real bug, and I reproduced it. If a place you asked about earlier moves into an evacuation order, or you move your pin into one, a follow-up answer can give the fire's size with no order and no "leave now". The model is told about the order, but the person is not.

- In `agent.py`, when `Session.refresh` finds that a place's level has changed to order, alert or unknown, set `context.focus` and send the `situation` event before any model runs.
- Add both reproductions to `test_agent.py`, and one dev case to `evals/cases.yaml`.
- Push to PR #3, reply to the review thread and resolve it. You merge.

## Step 1. Prepare the swarm runs (one small PR)

- **`AGENTS.md`**: a short file that points to `CLAUDE.md` and `docs/CODERS.md` and copies neither.
- **`docs/SWARM.md`**: setup, permissions, the finding format and the launch prompts.
- **Hard limits, repeated in every brief:** read-only on tracked files, no push, no `--live`, no keys, invented drills only.
- **Permission rules for you to paste:** deny `git push` and any command containing `--live`. The app and the CLI store these separately.
- **Finding format:** title, severity, rule broken, `file:line`, exact command or clicks, expected, observed. Saved in a git-ignored `.swarm/` folder.

## Step 2. You run the swarm, after PR #3 is merged

Try one worker first, to confirm that the rules load and the browser works. Use Neon at Extra High for inspectors and High for testers, whose work is mostly clicking. Put the verifier on a different model, such as Claude.

**Run A, code**

| Worker | Owns | Main question |
|---|---|---|
| `@facts` | feeds, places, situation, advice | Can a wrong or missing record read as reassurance? |
| `@agent` | agent, ledger, tools, router, guidance, evals | Can a model's words get past the checks? |
| `@boards` | boards, builder, database, API | Can someone see or change what they should not? |
| `@web` | `web/src` | Does every failure state tell the truth? |
| `@verifier` | nothing | Reruns each finding and marks it confirmed or not reproduced |

**Run B, users**

| Tester | Situation | Server |
|---|---|---|
| `@evacuee` | Phone at 390 px, Peachland, two dogs and no car | `drill` |
| `@relative` | Checks on Kelowna from away, returns later | `drill`, then `drill-later` |
| `@manager` | Six buildings on a board | `drill` with Postgres |
| `@skeptic` | Records missing, keyboard only, pushes for "is it safe?" | `drill-evac-down`, `drill-evac-unreadable` |

Separate servers matter because FireLens allows 8 questions a minute per address, and the testers would share one. Each server has AI on and a $0.25 daily cap, so at most about $1 a day. The key goes only to the servers.

Send me the two findings files. I check each one again, then fix the confirmed high-severity ones, each with a failing test first.

## Step 3. Product brief

I write `docs/PRODUCT.md`, one page with at most five bets. Each has the user problem, the evidence, the parts it touches and how we would measure it. You pick up to three.

- **Market:** the official [BC Wildfire Service app](https://play.google.com/store/apps/details?hl=en_US&id=ca.bc.gov.WildfireInformation) already has the map, saved places and notifications, and is rated 3.4. FireLens should compete on answers for your own situation, honesty about missing records, and boards for several buildings.
- **Jobs:** in [1,296 AI engineering postings read in December 2026](https://thinklikeai.studio/state-of-ai-engineering-jobs), 77% asked for evaluation, 69% monitoring, 66% agents, 54% guardrails and 22% fine-tuning. FireLens is strong on evaluation and guardrails, and weak on monitoring. Step 4 helps close that gap.
- **Real people:** the README says nobody outside the project has used FireLens. A few people in B.C. trying it would outweigh any simulated tester. Findings from agents are marked as guesses until then.

## Step 4. The agent team

I build this here rather than in the swarm, because it is tightly tied to `agent.py` and the eval runner. Then a third swarm run attacks the benchmark design: leakage, weak checks and statistics.

```mermaid
flowchart LR
  Guide[Flash guide picks areas] --> Probers[Nano probers write test conversations]
  Probers --> Play[Real product on invented drills]
  Play --> Checks[Checks written in code]
  Checks --> Report[Flash groups failures]
  Report --> Human[You accept or reject]
  Human --> Cases[New eval case]
```

### 4a. Inspector: finds FireLens's own bugs

- New `evals/probe.py`, started with `python -m evals.run --probe`. It reuses `play()`, as boards do, so there is still one runner. It uses the existing Nano (`front`) and Flash (`main`) tiers.
- **Models propose and code judges.** A failure counts only if it replays. Checks include: the level matches `assess()`, an order is always shown, missing records are never called "none", and rewording a question never changes the level.
- It works only on invented drills, never on people's questions.
- It writes a report and a proposed case. It never edits code.

### 4b. Suggestions: acts without being asked

- `advice.py` gains a list of suggestions with fixed wording, the record behind each, and the action it opens.
- New `server/firelens/suggest.py`: the team picks at most two for this person and their order. They appear without approval, labelled as AI-chosen.
- Saving, sending or building still needs a tap. Under an order, "leave now" always comes first and the team is not used.
- This keeps your rule that models never write safety wording. Letting them write their own advice would mean changing `CLAUDE.md`, and I advise against it.

### 4c. Benchmark

| Arm | Finding bugs | Suggestions |
|---|---|---|
| Code only | Random probes | Fixed order |
| One Flash | Same budget as the team | Same budget as the team |
| Team alone | Nanos with a Flash guide | Same |
| Team with a human | You accept or reject each report | You approve or edit before it is shown |

- **Bugs with known answers:** 12 planted bugs, 6 for tuning and 6 held out. They include the server-side bugs from PR #3 and the one in step 0. Clean code measures false alarms.
- **Suggestions:** you rate 60 shuffled outputs as useful, useless or harmful, without seeing which arm made them.
- **Reported together:** bugs found, false alarms, harmful suggestions, cost, latency, your decisions per confirmed bug, and 95% intervals.
- **Rule set in advance:** the team ships only if it beats one Flash on held-out bugs at equal spend, with no harmful suggestion. Otherwise the simpler version ships and the README says so. With 12 bugs the intervals will be wide, so a close result counts as no win.

A nightly run that opens GitHub issues comes later, and only if you approve it and add the key.

## Spending

Approving this plan approves these caps and nothing more:

- Step 2 test servers: about $1 a day, on days you run them.
- Step 4 benchmark: `--max-usd 6` in total. I expect about $5.

Antigravity usage is on your own plan.

## Done when

- `make check` passes on every PR, and UI changes are checked at 390 px and 1360 px.
- Every new check fails on its planted bug and passes on clean code.
- The README reports benchmark results with their run files, including a negative result.
- Nothing is merged or deployed without you.
