# Putting FireLens online

Vercel serves the pages and runs the API as one function in Montréal. Neon holds boards, conversations,
rate limits and the day's spending. **This has not yet run on either service** (see the end).

## Accounts

- **GitHub**, with this repository.
- **Vercel**. The free Hobby plan is for personal, non-commercial use only. An organisation needs Pro.
- **Neon**, for the database. It has no Canadian region, so boards (names, phone numbers, site addresses)
  would be stored in the United States. Decide that before anyone enters real details.
- **OpenRouter**, only to turn the AI on. **LangSmith**, only to look at traces.

## Settings

In Vercel: the project, Settings, Environment Variables. Paste keys there and nowhere else, saved as
**Secret** (also called sensitive). Never put one in a chat, an issue, a screenshot or a file in git.

| Name | What it is for |
|---|---|
| `FIRELENS_SOURCE` | `drill` shows invented fires and says so. `live`, or unset, shows official records. |
| `DATABASE_URL` | Neon's **pooled** connection string. Boards need it, and on Vercel so does the AI. |
| `CRON_SECRET` | A long random string you make up (`openssl rand -hex 32`). Without it the daily cleanup is off. |
| `FIRELENS_AI` | `on` allows paid model calls. Unset, there are none. |
| `OPENROUTER_API_KEY` | Pays for them. |
| `FIRELENS_DAILY_USD_CAP` | Most to spend in a day (UTC), in US dollars. 2.00 if unset. |
| `LANGSMITH_TRACING`, `LANGSMITH_API_KEY` | `true` and a key: trace drills. Both or nothing is sent. |
| `LANGSMITH_PROJECT`, `LANGSMITH_ENDPOINT` | Optional. A European account needs `https://eu.api.smith.langchain.com`. |

Set them for **Production**. Preview deployments build any branch and run its database changes, so give
Preview its own database (a Neon branch) or no `DATABASE_URL`. Never production's.

## The first time, in this order

1. In Neon, create a project in **AWS US East**, the region nearest Montréal. Copy the pooled connection
   string (its host name contains `-pooler`).
2. In Vercel, import the repository. Change no build setting: `vercel.json` sets the build, the region and
   the headers. Under Settings, set the Node.js version to 22.
3. Add `FIRELENS_SOURCE=drill`, `DATABASE_URL` and `CRON_SECRET`. No AI yet.
4. Deploy. The build log should say which migrations it applied. A failed migration stops the deployment.
5. Run the checks below.
6. To try the AI, still on drills: in OpenRouter make a key with a small credit limit that resets daily.
   Add `OPENROUTER_API_KEY`, `FIRELENS_AI=on` and a low `FIRELENS_DAILY_USD_CAP`. Redeploy; a changed
   setting only reaches a new deployment. Check again.
7. Go live: set `FIRELENS_SOURCE=live` and redeploy.

## Check that it worked

- `https://<address>/api/health` reports the `source` and `ai` you meant.
- The map draws and tilts to 3D. In drill mode the page says the fires are invented.
- Make a board with two buildings, close the tab, and open its link again.
- `curl -sI https://<address>/` shows `content-security-policy` and `x-frame-options`.
- `curl -s -o /dev/null -w '%{http_code}' https://<address>/api/cron/cleanup` prints `404`.
- Vercel, Settings, Cron Jobs: run the cleanup once. The log should show 200.
- With the AI on, ask something: the steps should appear one by one, not all at the end.

## Undo

- **A bad release:** Vercel, Deployments, Instant Rollback (Hobby can go back one release). Database
  changes are not undone; so far they only add tables.
- **Stop spending now:** disable the key in OpenRouter. Then remove `FIRELENS_AI` and redeploy.
- **Take it all down:** delete the Vercel project and the Neon project. The second deletes every board.

## Cost, and what limits it

- Vercel Hobby and Neon's free plan cost nothing within their allowances. Past them, expect the service to
  pause. Neon's free database also sleeps when idle, so the first request after a quiet spell is slower.
- Models, on the drill evals of 2026-12-26: about US$0.0006 a question and US$0.012 a board built.
- The daily cap stops new model calls until midnight UTC (calls already running can pass it slightly).
  Board building stops at half of it, and one draft at US$0.25 or 4 calls. Each address gets 8 questions
  a minute, and 20 builds and 10 new boards an hour. The OpenRouter key limit is the backstop.
- LangSmith's free plan allows about 5,000 traces a month, kept 14 days.

## When something is down

| What is down | What people get |
|---|---|
| The database | The map and place checks. Answers come from records, without AI. Boards say they are unavailable. |
| The models, or the cap is reached | Answers from records. Boards can still be edited by hand. |
| An official feed | That layer says unavailable, or shows the last good copy, at most 30 minutes old. Never "nothing found". |
| Address lookup | A request for a nearby town or a map pin. |

## Traces

With live records **nothing is ever sent**, whatever else is set: people's questions can hold addresses.
On drills, a trace shows the route, each model call with its tokens, cost and time, each tool, the checks
and the ending. Keys, street addresses, phone numbers and emails are hidden by pattern, which can miss
some: type no real details into a drill. Building a board is never traced.

Paid eval runs are traced when the same two variables are set in your shell; each failed case prints its
run id. To enter the key without it landing in your shell history: `read -rs LANGSMITH_API_KEY; export LANGSMITH_API_KEY`.

## Not yet proven

Plan limits and dashboard steps above come from web searches, not from use. Only a real deployment can show:

- that the build finds `make` and installs `uv` for the migrations;
- that the function's Python packages install (about 200 MB measured here; the limit is 500) and it
  holds `vercel.json` and the data files;
- that `/api/...` reaches the app with its own path, answers stream, and leaving stops a turn;
- that the CDN sends the headers, the daily call carries the secret, and `x-vercel-forwarded-for` is the
  visitor's address;
- that Neon's pooler behaves like the local one tried here (PgBouncer 1.22, transaction mode);
- that Montréal is available on your plan, and that traces arrive with a real LangSmith key.
