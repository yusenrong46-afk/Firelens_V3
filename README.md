# FireLens V3

**An agentic wildfire map for people in British Columbia.** Ask about a place, see what official
records say, and leave with something done: a checklist for your household, a message to your
family, or a place saved to check again.

> An independent project, not an emergency service. In danger, call 911. For orders and alerts, use
> [EmergencyInfoBC](https://www.emergencyinfobc.gov.bc.ca/) and your local authority.

**Status (alpha).** The map, place checks, checklists and messages work on live official feeds with
no AI. The agent and router are built and tested against scripted models. **No live-model score exists yet.**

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

## How a question is answered

```mermaid
flowchart LR
  Q[Question] --> T{Nano: which lane?}
  T -->|ordinary| F[Mistral 5 Flash]
  T -->|someone may be at risk| S[Claude Sonnet 5.6]
  F -->|inside an order or alert,<br>records missing, or failed a check| S
  F & S <--> K[8 tools]
  K <--> R[(Official records)]
  K --> M[Map, checklist, message]
  F & S --> C[Slots filled and checked by code]
  C --> A[Answer]
```

- **Code decides what is official.** Whether a point is inside an order or alert, every distance and
  every size is computed in [`situation.py`](server/firelens/situation.py). The status card is written by code
  and shown above the model's words.
- **The model cannot type a fact.** It writes `{{fire:K51490.size}}` and code fills it in. A slot no tool
  returned does not exist, so the draft is sent back.
- **Better models are bought by need.** [`router.py`](server/firelens/router.py) starts cheap and moves up when
  stakes are high or the cheap model fails. Each answer shows its route and cost.
- **Failure still answers.** If models are off, down, wrong or over the daily cap, the same records are shown.
- **Missing is not none.** A feed that fails is "unavailable", never an empty list.

| Module | Owns |
|---|---|
| `feeds.py`, `places.py` | Official layers and place lookup |
| `situation.py`, `advice.py` | The judgement about a place, and all safety wording |
| `ledger.py` | What was looked up, slots, checks on a draft |
| `tools.py`, `agent.py` | What the agent can do, and one turn |
| `llm.py`, `router.py` | One model call, and which model gets it |
| `api.py`, `web/` | HTTP and the interface |

## Evaluation

36 cases (24 for tuning, 12 held out) written from what people ask, grouped by job: understand, decide, act,
follow up, clarify, and cope with failures and attacks. One runner, [`evals/run.py`](evals/run.py).

| | Result | What it means |
|---|---|---|
| Worked solutions | 36 of 36 | Every case can be passed through the real tools and checks |
| No AI, records only | 18 of 36 | The floor. Models must earn their cost above this |
| Routed, Flash only, Sonnet only | **not run** | Paid: `python -m evals.run --live --policy routed,fast,careful --max-usd 3` |

A wrong answer about being inside an order or alert, or a forbidden claim, is counted separately as **critical**.
Live runs save full transcripts, the exact models, prompt and commit, and stop at the dollar cap.

Limits: the same author wrote the cases and the code, holdout cases are public, and the graders check outcomes,
not tone. Human review of transcripts is still needed.

## Data

Wildfires, perimeters, evacuation orders and alerts, and the provincial boundary: Province of British Columbia,
[Open Government Licence – British Columbia](https://www2.gov.bc.ca/gov/content?id=A519A56BC2BF44E4A008B33FCF527F61).
Addresses: BC Geocoder. Background map: © OpenStreetMap contributors. Drill fires are invented by
[`evals/make_drills.py`](evals/make_drills.py). Checklist steps are FireLens's own wording with links to official
sources; no agency has reviewed them.

Built with AI coding agents under human direction.
