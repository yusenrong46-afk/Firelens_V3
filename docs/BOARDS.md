# Boards: the contract

What every part of FireLens Boards agrees on. The board and its operations are defined in
[`board.py`](../server/firelens/board.py), which wins if this file disagrees.

## Rules
- A stored board holds no wildfire status, distance or fire name. `assess()` works them out on each view.
- Every change is a list of operations through `board.apply`: all of them, or none.
- Nothing a model proposes is saved until the user approves it.
- Tokens: 32 random bytes, URL-safe. Only a SHA-256 hash is stored. The browser keeps the token in the URL
  fragment (`/b/<id>#<token>`) and sends it as `Authorization: Bearer <token>`. Never log it or put it in a query.
- A wrong token, a revoked token and a missing board all answer 404 with the same body.
- No tenant names or numbers. People on a board are staff.

## Routes
`edit` needs the edit token; `view` accepts either.

| Route | Who | Body | Answer |
|---|---|---|---|
| `POST /api/boards` | anyone | `{title, ops}` | `201 {id, edit_token, version}` |
| `GET /api/boards/{id}` | view | | `BoardView` |
| `POST /api/boards/{id}/ops` | edit | `{version, ops}` | `BoardView`; `409` if `version` is old |
| `POST /api/boards/{id}/undo` | edit | `{version}` | `BoardView` of the version before, saved as a new version; again goes further back, `409` at the start |
| `POST /api/boards/{id}/view-link` | edit | | `{view_token}`; any earlier view link stops working |
| `DELETE /api/boards/{id}/view-link` | edit | | `204` |
| `DELETE /api/boards/{id}` | edit | | `204`; the board, its versions and links are gone |
| `POST /api/build` | anyone, or edit when `board` is sent | `{text, board?: id, version?}` | SSE: `step`, then `preview` or `question` or `failed` |
| `POST /api/build/{draft}/answer` | draft token | `{choices?: {"<site name>": Spot \| "another address"}, text?}` | SSE, as above. `text` corrects the draft in words |
| `POST /api/build/{draft}/approve` | draft token | `{preview: id}` | `201 {id, edit_token?, version}` |

```
BoardView = {
  id, role: "edit" | "view", version, updated_at,
  board: Board,                      # phone numbers blank for role "view"
  source, as_of, as_of_text,         # which records, and when they were taken
  sites: {<site id>: {situation: Situation, steps: Step[], message: string}}
}
step     = {type, step: "planning" | "finding addresses" | "checking"}
preview  = {type, preview: id, draft, draft_token, board: Board, sites, source, as_of, as_of_text: as above,
            changes: string[], note, usd}
question = {type, draft, draft_token, sites: [{name, address, candidates: Spot[]}]}
failed   = {type, message}             # a later step that fails leaves what was shown as it was
```
`changes` is written by code from the two boards, never by a model: `Add: Penticton office, Penticton (town centre), Sam`.
`note` is the model's one sentence about anything it left out, held to the same text checks as the board.
A `question` is asked for every site whose address has no single match; nothing is guessed.

The model sees the request, names, addresses, tasks and sections. It never sees points, board ids, tokens or stored
phone numbers, and a phone number typed into other text is masked. It can type no fire or evacuation status, distance, or
number nobody gave: such a draft goes back to it. A draft costs at most US$0.25 and four calls, and boards may use
at most half of the day's budget, so questions about fires keep an answer.

`409` means: the board has moved on; a step is still running; nothing is ready to approve; or the `preview` approved is
not the latest, and then `detail.preview` holds the one to look at. `503` with `type: "failed"` means the builder is off,
out of budget or without its database. Any refusal is `{detail: {message, …}}`.
An operation sent by a person that the board refuses answers `422 {message}`, with the text of the `BoardError`.

## Storage
Plain SQL in `server/firelens/migrations/*.sql`, applied in order by `python -m firelens.db migrate`.

| Table | Columns |
|---|---|
| `boards` | `id, edit_hash, view_hash null, version, spec jsonb, created_at, updated_at, opened_at` |
| `board_versions` | `board_id (cascade), version, before, spec jsonb, created_at`; the last 50 are kept |
| `conversations` | `id_hash, state jsonb, busy_until, used_at`; deleted after 24 hours |
| `spend` | `day, usd` |
| `rate_limits` | `key_hash, window_start, hits` |
| `drafts` | `id, token_hash, board_id null, busy_until, created_at`; deleted once approved, or after 24 hours |
| LangGraph's checkpoint tables | the work behind each draft, with its addresses; made by `migrate`, deleted with the draft |

Boards unopened for 180 days are deleted. With no `DATABASE_URL` the map and place checks work, and the assistant
keeps its conversation, spend and limits in memory; boards answer `503`.
Neon pools connections per transaction: no session-level locks, `LISTEN`, or `SET`.
