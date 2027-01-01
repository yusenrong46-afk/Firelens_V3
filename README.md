# FireLens V3

**An agentic wildfire map for people in British Columbia.** Ask about a place, see what official
records say, and leave with something done: a checklist for your household, a message to your
family, or a place saved to check again.

https://github.com/user-attachments/assets/1d3e766a-d62f-4e32-9946-70950bd860e5

**[Try the demo](https://firelens-demo.cloud.run)**: every fire in it is invented, and boards are switched off there.

**Watch the 80-second film above** (with sound and captions). The fire in it is invented. [Download the film](docs/media/firelens.mp4).

> An independent project, not an emergency service. In danger, call 911. For orders and alerts, use
> [EmergencyInfoBC](https://www.emergencyinfobc.gov.bc.ca/) and your local authority.

**Status (alpha).** The map, place checks, checklists and messages work on live official feeds with
no AI. The agent and the board builder have been evaluated live on invented fires (below). Boards, for
people who look after several buildings, are at `/boards` on a server with a database: describe them in a sentence or add them one by one.
Nobody outside the project has used it yet.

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
`make check` runs what CI runs, all of it free. To put FireLens online (Vercel and Neon), see [docs/DEPLOY.md](docs/DEPLOY.md).

## How a question is answered

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/media/how-it-works-dark.svg">
  <img src="docs/media/how-it-works-light.svg" width="700" alt="How FireLens answers, in six steps. You ask: I’m in Peachland, should I be worried? AI asks for a tool. Code measures the official records: inside an evacuation order, so the card says Leave now. AI writes a sentence with a blank. Code checks the sentence and fills the blank from the record. You decide what to do.">
</picture>

Mistral 5 Nano reads each question first. General questions it answers from approved guidance; anything about a place, or about
now, goes to Mistral 5 Flash, which has the eight tools. If Flash is down, or two of its drafts fail the checks, Claude Sonnet 5.6 takes over.

- **Code decides what is official.** Whether a point is inside an order or alert, every distance and
  every size is computed in [`situation.py`](server/firelens/situation.py). The status card is written by code
  and shown above the model's words.
- **The model cannot type a fact.** It writes `{{fire:K51490.size}}` and code fills it in. A slot no tool
  returned does not exist, so the draft is sent back.
- **What was found cannot be left out.** If records turn up near a place and the draft uses none of them, it is sent
  back too, whatever its wording or language. This catches "there are no fires near you" when the records say otherwise.
- **No list of allowed questions.** Nano has no records tools, so it can only answer from approved passages or
  hand over. Each answer shows its route and cost.
- **An order comes first.** If the place is inside an order, code puts "leave now" above whatever the model wrote.
- **Failure still answers.** If models are off, down, wrong or over the daily cap, the same records are shown.
- **Missing is not none.** A feed that fails is "unavailable", never an empty list. An evacuation record that cannot be read
  makes the places near it "unknown", and a saved place reads "no change" only after it was checked.
- **Facts do not outlive their records.** When the records are newer, or the pin has moved, what an earlier turn looked up is read again.
  A place that is now in an order or alert, or unknown, is shown before any model runs, whatever is asked next.
  So is one that can no longer be checked: an address that cannot be located again, or a place beyond the last 20.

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
| `tracing.py` | What may be sent to LangSmith: invented drills and eval runs, never live records |

## Evaluation

62 cases (44 for tuning, 18 held out) written from what people ask, grouped by job: understand, decide, act,
follow up, clarify, and cope with failures and attacks. One runner, [`evals/run.py`](evals/run.py).

| | Result | What it means |
|---|---|---|
| Worked solutions | 62 of 62 | Every case can be passed through the real tools and checks |
| No AI, records only | 29 of 62 | The floor. Models must earn their cost above this |

Live runs, 2026-12-26, three attempts per case, no critical misses ([`evals/results.json`](evals/results.json)):

| Questions | Tuning (38 cases) | Held out (18) | Cost per turn | Median / p95 time (tuning) |
|---|---|---|---|---|
| Routed: Nano, then Flash (the product) | 112 of 114 | 52 of 54 | $0.0006 | 7.4 s / 13.8 s |
| Nano alone, with all tools | 113 of 114 | 52 of 54 | $0.0003 | 4.9 s / 9.2 s |
| Flash alone | 112 of 114 | 53 of 54 | $0.0006 | 6.7 s / 12.8 s |

These runs came before FireLens began sending back drafts that leave out records found nearby, before counts were split by
status and distance, and before the six newest tuning cases. No model has been run on those.

**These cases do not separate the three.** Attempts at the same case are not independent, so the true uncertainty is
wider than 114 attempts suggest. What does differ: the router answers general questions in about 1 s against Flash's 3 s, and is
about 0.7 s slower than Flash about a place. Asked about smoke on a nearby hill, Nano alone twice asked for an address
without a link for reporting it.

| Boards from a sentence | Tuning (16 cases, twice) | Held out (4 cases, three times) | Cost per board | Median / p95 time (tuning) |
|---|---|---|---|---|
| Sonnet (the product) | 32 of 32 | 12 of 12 | $0.012 | 1.7 s / 6.0 s |
| Flash | 30 of 32 | 12 of 12 | $0.0002 | 1.7 s / 4.0 s |

Flash's two misses are one case: told only a board's name, it made an empty board without asking about the buildings.

What the runs changed: "Is Drill Pass out?" names a fire, and every model gave up because the place tool only said there was no such
place. The tool now gives the fire's record. The graders had misread some honest answers as wrong, and were corrected
before the held-out cases were run. A person has not read the transcripts. An AI agent read every flagged tuning answer.

Older runs in the same file, on 36 cases and an earlier router, include Sonnet alone at $0.021 a turn. It did no better.

To repeat it (paid): `python -m evals.run --live --policy routed,front,main --split dev --repeat 3 --max-usd 1`, and add `--boards`
with `--policy expert,main` for the 20 board cases in [`evals/boards.yaml`](evals/boards.yaml).

A wrong answer about being inside an order or alert, or a forbidden claim, is counted separately as **critical**.
Live runs save full transcripts, the exact models, prompt and commit, and stop at the dollar cap.

Limits: the same author wrote the cases and the code, holdout cases are public, and the graders check outcomes,
not tone. Human review of transcripts is still needed.

**Planted bugs.** To measure what finds bugs in FireLens, [`evals/bugs.py`](evals/bugs.py) holds six with known answers, and six
more are held out. `python -m evals.run --bug small-radius` turns one on, for that run only: it edits functions in memory, and the
server has no switch for it. [`evals/checks.py`](evals/checks.py) judges a conversation against the records with code alone,
and a failure counts only if it replays. On clean code it raises no false alarm on the worked solutions or the no-AI answers.

## Data

Wildfires, perimeters, evacuation orders and alerts, and the provincial boundary: Province of British Columbia,
[Open Government Licence – British Columbia](https://www2.gov.bc.ca/gov/content?id=A519A56BC2BF44E4A008B33FCF527F61).
Addresses: BC Geocoder. Background map: © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), served by
[OpenFreeMap](https://openfreemap.org/) in the [OpenMapTiles](https://openmaptiles.org/) schema; heights from
[Terrain Tiles](https://registry.opendata.aws/terrain-tiles/) on AWS. A visitor's browser asks both for the area on
screen, so they see an IP address and roughly where it is looking, but no page address, pin or building. Drill fires are invented by
[`evals/make_drills.py`](evals/make_drills.py). Checklist steps are FireLens's own wording with links to official
sources; no agency has reviewed them.

## Licence

FireLens's own code and writing are under the [MIT licence](LICENSE). The official records, map data and the map
images made from them keep their owners' terms, listed under [Data](#data). The film is made with Remotion, which has
[its own licence](video/README.md).

Built with AI coding agents under human direction.
