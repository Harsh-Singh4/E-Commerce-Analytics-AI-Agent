# Analytics benchmark

The development set has 12 questions for iteration. The held-out set has 40 questions for the final evaluation. It includes 30 queries, 5 requests that need clarification, and 5 requests for data outside the demo schema. Relative-date questions use July 1, 2025 unless the case supplies a different as-of date.

Run from the project root after starting PostgreSQL and loading the demo seed.

```powershell
.\.venv\Scripts\python.exe -m eval.run_benchmark --split development --references-only
.\.venv\Scripts\python.exe -m eval.run_benchmark --split development --context rag
.\.venv\Scripts\python.exe -m eval.run_benchmark --split heldout --context both
```

Live runs use the same model settings as the API. Copy .env.model.example to .env.model, choose gemini or openai with ANALYTICS_PROVIDER, and fill in GOOGLE_API_KEY or OPENAI_API_KEY for that provider. Environment variables with the same names override file settings. The both mode runs the same questions with the same model and SQL policy. One run receives only the schema docs. The other receives both approved schema views and the relevant KPI definitions retrieved for the question. Progress appears on standard error and the JSON report goes to standard output.

Reference SQL reads the source tables in a separate read-only transaction. Query scoring compares cell values in the column order specified by the case. Unordered rows are compared as multisets, which preserves duplicate counts. Ranked queries use the order and tie rule in the question. Numeric strings and numbers are normalized, USD amounts and percentages are compared at two decimal places, and null stays distinct from zero. The report also checks the reported UTC date window for answerable questions. A clarification or unsupported result must include a message and leave the database untouched.

Latency measures the full workflow per question, including retrieval, model calls, and MCP when used. The report uses the median for p50 and the nearest-rank observation for p95. A references-only run outputs the hand-written SQL and expected rows for inspection. A live run reports each case ID and the expected and observed rows for failed answerable cases.

If the provider reports a rate limit or rejects the credentials, the runner saves the results through that attempt and notes the stop reason. Use the requested and attempted case counts when reading a partial report.

## LangSmith

Set LANGSMITH_TRACING to true and configure LANGSMITH_API_KEY in the local environment to publish traces. LANGSMITH_PROJECT can override the default ecommerce-analytics project. Start the API or benchmark from that environment.

Use the run ID from the API, Streamlit, CLI, or benchmark report to find the matching trace. The trace includes stage timings, retrieval document IDs, model token counts when available, query attempts, and error codes. Benchmark traces also carry the case ID and context mode. Trace payloads are limited to metadata.
