# FINN Interview Study Guide

## 90-second project pitch

I built FINN to help investors answer two questions. What changed in my portfolio? And did management deliver on what it promised?

FINN is a FastAPI application with an Alpine.js frontend and Neon Postgres. It has two main flows. **Push** fetches official exchange filings and daily market data on a schedule, processes them into feed cards, and evaluates alert rules. The Today screen reads stored results, so opening it does not wait for an exchange or a model call.

**Pull** starts when the user researches a ticker. FINN serves a recent report or starts a background job and streams progress. It discovers document links on Screener, downloads the publisher’s PDFs, and stores text by page. Gemini extracts management promises and reported outcomes with quotes and page numbers. Python checks the quotes, matches the promised metric and period to the reported outcome, and computes the verdict.

For example, if management guided for **8–10% FY26 revenue growth** and later reported **7%** for FY26, Python marks that promise **Missed**. Gemini explains the result from the evidence, and the user can open the cited pages. For natural-language questions, Copilot uses hybrid retrieval over document chunks and reads structured data such as the promise ledger.

## Whiteboard architecture

```text
BSE / NSE / Yahoo → Scheduled ingest → Feed and alerts → Postgres
Publisher PDFs → Page text → Gemini extraction → Python verification → Report and ledger
Browser → FastAPI → Copilot → Postgres search and read tools → Cited answer
```

Draw the browser, FastAPI, and Postgres first. Then add the scheduled ingest and on-demand research paths. Explain that the feed is preprocessed for fast reads, fresh research runs as a job because it involves downloads and model calls, and Copilot retrieves evidence after receiving the question.

## Technical questions and answers

### How do you reduce hallucinations?

I separate extraction, verification, calculation, and explanation. Gemini returns structured fields with a quote and page. Python checks the source page, then verifies that an extracted actual appears in its quote. An unsupported promise bound is cleared. The ledger computes the verdict, and the explanation passes citation and number checks before display. [Extraction](../finn/research/engine.py#L219) · [Output guards](../finn/guards.py#L54)

The final prose guard compares numbers against the whole evidence set. A sentence can use a real number with the wrong metric and still pass. A useful improvement would be claim-level verification against the specific cited passages. [Copilot verification](../finn/copilot.py#L272)

### How does fuzzy matching work?

Python normalizes case, whitespace, and quotation marks, then tries an exact substring match. A fuzzy match requires a RapidFuzz score of at least 90 and the quote’s numeric tokens on the candidate page. Research checks the cited page and its immediate neighbors and corrects the citation when a neighbor matches. [Quote verification](../finn/grounding.py#L32)

### Is the entire system RAG?

Copilot uses RAG when it retrieves document chunks relevant to a question. It can also read structured data, including ledger rows and metrics. Core research uses targeted extraction from management remarks and selected annual-report pages to build the ledger. [Copilot](../finn/copilot.py#L190) · [Research](../finn/research/engine.py#L401)

### Why use pgvector?

The document chunks, metadata, and application data already live in Postgres. pgvector adds semantic retrieval in the same database. FINN combines keyword and vector rankings, and the keyword leg can still provide evidence when vector search is unavailable. [Hybrid retrieval](../finn/retrieval.py#L91)

### What gets cached?

Completed reports and deep dives are reusable for seven days by default. Postgres also retains saved extractions, model responses, and embeddings. The server keeps short-lived feed and holding caches, and the browser caches the PWA shell. A forced report rebuild can still reuse parsed pages and prior extractions. [Research cache](../finn/research/engine.py#L570) · [Model cache](../finn/llm/router.py#L248) · [Feed cache](../finn/feed/digest.py)

### How does a CFO resignation reach the user?

The official exchange filing supplies the event. The feed classifies it, Gemini extracts the name, role, change, and date from the PDF, and Python checks the supporting quote. If enabled, an alert rule can surface the event. FINN can also attach a career bio with source links, using Tavily first when configured and Gemini with Google Search as a fallback. [Management extraction](../finn/enrich/mgmt.py#L41) · [Alert evaluation](../finn/alerting/engine.py#L321)

### Is the feed real time?

FINN monitors official disclosures on a schedule and uses daily market data. The scheduled refresh slots are 08:00, 16:30, 19:00, and 22:00 IST. The app also supports manual refresh. [Ingest schedule](../.github/workflows/ingest.yml) · [Manual refresh](../api.py#L104)

### What happens if a dependency fails?

The source chain falls back where another provider is available and retains the last stored data. Source health records the last successful refresh. If Postgres is unreachable, selected reads can serve the bundled demo snapshot. [Source fallback](../finn/sources/chain.py#L208) · [Demo snapshot](../finn/snapshot.py)

### How do you prevent overlapping work?

Scheduled ingestion takes an atomic lease in Postgres. Unique keys and conflict handling protect repeated writes for records such as daily prices. Research job status is persisted, while execution and same-ticker deduplication live in the web process. [Ingest lease](../finn/ingest.py#L37) · [Research execution](../finn/research/engine.py#L596)

### How did you test it?

The local test run passed 243 tests, including source parsing, ledger decisions, alert rules, and model-router behavior. The repository also has separate output-quality evaluations and a browser golden-path script. The 243-test result covers the local test suite. [Tests](../tests/) · [Evaluations](../evals/run.py) · [Browser journey](../tests/e2e/golden_path.py)

## What I would change before scaling

I’d move research execution to a durable queue with separate workers so a web restart does not strand jobs and research can scale independently of page traffic. Before serving distinct portfolios, I’d add authentication and per-user state. I’d also strengthen grounding by verifying each generated claim against its specific citation.

## One-minute practice question

**Walk me through how FINN decides whether management delivered a promise. Where can it still go wrong?**

Use the 8–10% versus 7% example. Identify the two source quotes, explain the exact-period match and Python verdict, then describe the remaining gap in the prose check.
