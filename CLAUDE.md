# Working on FireLens V3

Purpose: a person in B.C. learns what official wildfire records say about a place and does something about it.
Judge every change by that.

## Rules that do not bend
- Code owns facts. Evacuation status, numbers, dates and safety wording never come from a model.
  Safety wording about a place lives only in `advice.py`; general passages only in `data/guidance.yaml`, each with an official link.
- Missing data is `unavailable`, never an empty list, and never "nothing found".
- FireLens never says a person or place is safe, or that they may stay or return.
- Models see place names, not coordinates of pins or saved places, and never a board's tokens or stored phone numbers.
- A board never stores a status, and nothing a model proposes is saved until a person approves it. No tenants' details.
- Drills are invented and always labelled.
- Paid model calls need the owner's say-so and a `--max-usd` cap. No push to `main`, deploy or merge without being asked.

## Keep it small
- One owner per concern (table in README). No second runner, no versioned copies of files, no `v2/` folders: Git has history.
- Behaviour goes in tools and code before the prompt. The prompt stays under 3,000 characters (tested) and never names an eval case.
- Do not grow the regexes in `ledger.py` to chase wordings. If a claim matters, make code own it.

## Evals
- A bug becomes a case in `evals/cases.yaml` (or `evals/boards.yaml`) with a worked solution, then a fix.
- Tune on `dev`. Read `holdout` only to report. Compare policies on the same commit.
- Report intervals, critical misses, cost and latency together. Never quote a score without its run file.

## Checks
`make check` runs everything free. For UI changes, run `make drill` and look at it at 390 px and 1360 px.
