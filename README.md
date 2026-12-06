# E-Commerce Analytics AI Agent

Ask questions about paid sales, order counts, average order value, and repeat buyers. The app returns an answer, result rows, the generated SQL, and the glossary entries it retrieved. The demo uses synthetic e-commerce data from January through June 2025.

**Example** · “What was average order value in June 2025?” returned **$605.73** in the live Gemini demo. A hand-written PostgreSQL query gives the same result across **317** paid orders.

[Watch the demo recording](docs/demo.webm) for a June AOV query, a clarification, and the corresponding local trace. The recording uses scripted planning with live PostgreSQL.

## Analyst walkthrough

Compare May and June to see whether the change in gross paid sales came from order volume or average basket value.

| Month | Gross paid sales | Paid orders | Average order value |
| --- | ---: | ---: | ---: |
| May 2025 | $194,280.82 | 288 | $674.59 |
| June 2025 | $192,017.30 | 317 | $605.73 |

Sales fell **$2,263.52** even as June added **29** paid orders. Average order value fell **$68.86**, and Outdoors had the largest category decline at **$5,320.79**. A follow-up analysis would break down the Outdoors change by units sold, realized price, and product mix. [Reference SQL](db/reference/may_june_sales.sql)

## How it works

```mermaid
flowchart LR
    Chat[Streamlit chat] --> API[FastAPI]
    API --> Agent[LangGraph workflow]
    Agent --> Glossary[Schema and KPI retrieval]
    Agent --> Model[Gemini or OpenAI planner]
    Agent --> MCP[Read-only MCP query tool]
    MCP --> DB[(PostgreSQL analytics views)]
```

1. The planner receives both approved schema views and keyword-matched KPI definitions.
2. The model proposes SQL, asks for clarification, or explains which data is needed.
3. MCP validates one PostgreSQL `SELECT` against two approved views and runs it as `ecommerce_reader`. Queries use a read-only transaction, a three-second statement timeout, and a 200-row cap with a truncation flag.
4. LangGraph formats the returned rows, includes the UTC date window, and allows one repair for a recoverable SQL execution error. Optional LangSmith traces record stage timings, document IDs, and error codes.

## Run locally

Use Python 3.12, [uv](https://docs.astral.sh/uv/), and Docker Desktop with Compose. Start Docker Desktop, then run these commands from the project root in PowerShell.

```powershell
uv venv --python 3.12
uv pip install --link-mode copy --python .venv/Scripts/python.exe -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
if (-not (Test-Path .env.model)) { Copy-Item .env.model.example .env.model }
```

Set a local `POSTGRES_PASSWORD` in `.env` before starting a fresh database. In `.env.model`, set `GOOGLE_API_KEY` for Gemini. The default model is `gemini-3.1-flash-lite`. To use OpenAI, set `ANALYTICS_PROVIDER=openai` and provide `OPENAI_API_KEY`. Set `ANALYTICS_MODEL` to override the selected provider's default. The seed and setup scripts create `ecommerce_demo` and the separate reader credentials.

```powershell
docker compose up -d --wait
.\.venv\Scripts\python.exe db\seed_demo.py
.\.venv\Scripts\python.exe db\setup_reader.py
```

Start FastAPI and Streamlit in separate terminals.

```powershell
.\.venv\Scripts\python.exe -m uvicorn api.main:app --host 127.0.0.1 --port 8000
```

```powershell
.\.venv\Scripts\python.exe -m streamlit run ui/app.py --server.address 127.0.0.1
```

Open [the chat](http://127.0.0.1:8501) or [the API docs](http://127.0.0.1:8000/docs). If you change `POSTGRES_PORT`, set `ANALYTICS_DB_PORT` to the same host port before running the agent or API. Relative-date questions default to an as-of date of July 1, 2025.

### Query the API

```powershell
$question = @{ question = 'What was average order value in June 2025?' } | ConvertTo-Json
Invoke-RestMethod -Uri 'http://127.0.0.1:8000/ask' -Method Post -ContentType 'application/json' -Body $question
```

`GET /health` reports service status and whether a planner is configured. `POST /ask` returns the result and a run ID you can match to an optional LangSmith trace. See the [tracing setup](eval/README.md#langsmith).

## Evaluate and test

The benchmark contains 12 development questions and 40 held-out questions. The held-out set includes 30 SQL cases, five requests for clarification, and five requests for unavailable data. Reference SQL runs against the source tables in a separate read-only transaction.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m eval.run_benchmark --split heldout --references-only
.\.venv\Scripts\python.exe -m eval.run_benchmark --split heldout --context both
```

The live benchmark compares schema-only context with both approved schema views plus retrieved KPI definitions. It reports SQL result accuracy, date-window accuracy, clarification and unsupported handling, and end-to-end p50 and p95 latency. The [benchmark guide](eval/README.md) defines the scoring rules.

### Revised planner results

In one Gemini 3.1 Flash-Lite run, the revised planner passed **39 of 40** held-out questions and matched reference SQL and the required date window on **30 of 30** query cases. It got **4 of 5** clarification cases and **5 of 5** unsupported cases right. End-to-end latency was **3.74 s** at p50 and **14.77 s** at p95. [Per-case report](eval/results/gemini-3.1-flash-lite-hybrid-heldout.json)

### Earlier Gemini results

Gemini 3.1 Flash-Lite completed the same 40 held-out questions in each mode. [Per-case report](eval/results/gemini-3.1-flash-lite-heldout.json)

| Metric | KPI and schema retrieval | Schema only |
| --- | ---: | ---: |
| Overall pass rate | 27/40 (67.5%) | 33/40 (82.5%) |
| SQL result accuracy | 22/30 (73.3%) | 27/30 (90.0%) |
| Correct SQL results and date window | 22/30 | 27/30 |
| Clarification requests handled | 2/5 | 1/5 |
| Unsupported requests handled | 3/5 | 5/5 |
| End-to-end p50 latency | 6.74 s | 4.85 s |
| End-to-end p95 latency | 59.34 s | 35.45 s |

Two answerable questions received no retrieved context and went to clarification in retrieval mode. Both modes classified two empty-period questions as unsupported. The scores also include five planning errors in retrieval mode and one in schema-only mode, including provider availability errors.

The dataset covers paid orders and item values in USD. Conversion, refunds, inventory, and margins require additional data. Retrieval behavior depends on the glossary's keyword aliases, and the query runner accepts a fixed PostgreSQL subset.

## Project layout

| Path | Contents |
| --- | --- |
| `agent/` | Retrieval, model planning, workflow, and tracing |
| `mcp_server/` | MCP transport, SQL validation, and restricted query execution |
| `db/` | Schema, views, deterministic seed, reader setup, and reference SQL |
| `knowledge/` | Metric and schema definitions with example queries |
| `api/` and `ui/` | FastAPI and Streamlit entry points |
| `eval/` | Development and held-out cases, scoring, and reference queries |
| `tests/` | Automated tests for retrieval, SQL policy, workflow, provider handling, and tracing |
