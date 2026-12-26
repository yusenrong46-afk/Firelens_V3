# FireLens V3

**An agentic wildfire map for people in British Columbia.** Ask about a place, see what official
records say, and leave with something done: a checklist for your household, a message to your
family, or a place saved to check again.

> An independent project, not an emergency service. In danger, call 911. For orders and alerts, use
> [EmergencyInfoBC](https://www.emergencyinfobc.gov.bc.ca/) and your local authority.

**Status (alpha).** The map, place checks, checklists and messages work on live official feeds with
no AI. An earlier version of the agent had a first live evaluation on invented fires (below). Boards, for
people who look after several buildings, can be built from a sentence through the API but have no screens yet. Nobody outside the project has used it yet.

## Run it

Needs Python 3.12+, [uv](https://docs.astral.sh/uv/) and Node 22.

```bash
make setup
```

```bash
make drill
```

Open http://127.0.0.1:8000. `make drill` uses invented fires. `make live` uses today's official records.
To turn the agent on (paid model calls), set `OPENROUTER_API_KEY` and `FIRELENS_AI=on` first.
Boards need Postgres: set `DATABASE_URL`, then run `python -m firelens.db migrate`. Everything else works without it.

## How a question is answered

```mermaid
flowchart LR
  Q[Question] --> N[Mistral 5 Nano]
  N -->|general question| G[(Approved guidance)]
  G --> C
  N -->|a place, or what is happening now| F[Mistral 5 Flash]
  F <--> K[8 tools]
  K <--> R[(Official records)]
  K --> M[Map, checklist, message]
  F --> C[Slots filled and checked by code]
  C -->|failed twice, or Flash is down| S[Claude Sonnet 5.6]
  S <--> K
  S --> C
  C --> A[Answer]
```

- **Code decides what is official.** Whether a point is inside an order or alert, every distance and
  every size is computed in [`situation.py`](server/firelens/situation.py). The status card is written by code
  and shown above the model's words.
- **The model cannot type a fact.** It writes `{{fire:K51490.size}}` and code fills it in. A slot no tool
  returned does not exist, so the draft is sent back.
- **No list of allowed questions.** Nano has no records tools, so it can only answer from approved passages or
  hand over. Each answer shows its route and cost.
- **An order comes first.** If the place is inside an order, code puts "leave now" above whatever the model wrote.
- **Failure still answers.** If models are off, down, wrong or over the daily cap, the same records are shown.
- **Missing is not none.** A feed that fails is "unavailable", never an empty list.

| Module | Owns |
|---|---|
| `feeds.py`, `places.py` | Official layers and place lookup |
| `situation.py`, `advice.py` | The judgement about a place, and the safety wording about it |
| `guidance.py`, `data/guidance.yaml` | Approved passages on general topics, and the search over them |
| `ledger.py` | What was looked up, slots, checks on a draft |
| `tools.py`, `agent.py` | What the agent can do, and one turn |
| `llm.py`, `router.py` | One model call, and which model gets it |
| `board.py`, `boards.py`, `boards_api.py` | Boards: what may change, storage and links, routes ([contract](docs/BOARDS.md)) |
| `builder.py`, `proposals.py`, `build_api.py` | A board from a sentence: the graph, what a model sees and may write, routes |
| `db.py`, `serving.py` | Postgres and the state servers share; whom to count, and turns that always end |
| `api.py`, `web/` | HTTP and the interface |

## Evaluation

56 cases (38 for tuning, 18 held out) written from what people ask, grouped by job: understand, decide, act,
follow up, clarify, and cope with failures and attacks. One runner, [`evals/run.py`](evals/run.py).

| | Result | What it means |
|---|---|---|
| Worked solutions | 56 of 56 | Every case can be passed through the real tools and checks |
| No AI, records only | 21 of 56 | The floor. Models must earn their cost above this |

First live run, 2026-12-26, on the first 36 cases and the router before this one, one attempt per case ([`evals/results.json`](evals/results.json)):

| | Tuning cases | Held out | Cost per turn | Median / p95 time (tuning) |
|---|---|---|---|---|
| Routed | 24 of 24 | 12 of 12 | $0.012 | 5.9 s / 9.8 s |
| Flash only | 24 of 24 | 12 of 12 | $0.0005 | 5.5 s / 10.6 s |
| Sonnet only | 24 of 24 | 12 of 12 | $0.021 | 5.0 s / 6.5 s |

**These cases do not separate the three.** 12 of 12 is still consistent with a true rate of 76%. The router costs about
40% less than Sonnet alone, but nothing here shows it answers better than Flash alone. Twenty harder ones have been added
since, and the router has been replaced. Neither has been run live yet.

How the tuning score got there: the first pass was 22, 21 and 23 of 24. Real faults were fixed (it wrote Python on
request; Flash ran out of output tokens). Some failures were the grader misreading denials such as "that does not mean there is
no order", so those now go to a person to read. The tuning scores above use the corrected graders. The held-out
transcripts showed one fault the graders missed (raw `follow_ups` text in two answers), fixed since and not re-run live.

To repeat it (paid): `python -m evals.run --live --policy routed,front,main,expert --split dev --max-usd 3`

Another 20 cases, in [`evals/boards.yaml`](evals/boards.yaml), describe what someone types to build or change a board and what
the result must hold. Their worked solutions pass; no model has been run on them (`--boards`, paid with `--live`).

A wrong answer about being inside an order or alert, or a forbidden claim, is counted separately as **critical**.
Live runs save full transcripts, the exact models, prompt and commit, and stop at the dollar cap.

Limits: the same author wrote the cases and the code, holdout cases are public, and the graders check outcomes,
not tone. Human review of transcripts is still needed.

## Data

Wildfires, perimeters, evacuation orders and alerts, and the provincial boundary: Province of British Columbia,
[Open Government Licence – British Columbia](https://www2.gov.bc.ca/gov/content?id=A519A56BC2BF44E4A008B33FCF527F61).
Addresses: BC Geocoder. Background map: © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), served by
[OpenFreeMap](https://openfreemap.org/) in the [OpenMapTiles](https://openmaptiles.org/) schema; heights from
[Terrain Tiles](https://registry.opendata.aws/terrain-tiles/) on AWS. A visitor's browser asks both for the area on
screen, so they see an IP address and roughly where it is looking, but no page address, pin or building. Drill fires are invented by
[`evals/make_drills.py`](evals/make_drills.py). Checklist steps are FireLens's own wording with links to official
sources; no agency has reviewed them.

Built with AI coding agents under human direction.
