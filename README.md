# FINN: has anything happened that changes why I own this?

**Live demo:** https://finn-ypgk.onrender.com  (responsive web app for desktop, laptop and mobile; free hosting may take ~30 s to wake)

FINN is a decision-support agent for an investor who owns Indian stocks. It watches your portfolio and tells you only what matters (**Push**), and it researches any NSE company from primary documents on demand (**Pull**). It never says buy, sell or hold, and it never places orders.

Built for the ENAM AI Engineer Build Challenge.

## Desktop market desk and measured efficiency

The desktop landing page is a market desk with an NSE benchmark panel, a filterable and sortable portfolio watchlist, recent exchange disclosures, and a review queue. On phones the existing Today feed remains the landing page, with Markets available in navigation. The data and review workers operate independently and share a cached, timestamped snapshot. NSE indices refresh at most once every two minutes during the Indian cash session. Yahoo Finance fills gaps in index quotes. Daily company bars remain available outside the live quote path. A review signal is rule based and requires fresh source dates. This is portfolio research and review prioritisation, never an order or trading recommendation.

The evals.desk_efficiency benchmark uses a temporary SQLite database, 20 synthetic holdings and deterministic mocked market quotes. It measures the API data workers, generated payload and embedding path, with Gemini access replaced by a counted test client.

| Evaluation | Before | After |
|---|---:|---:|
| Repeated market desk reads | No market desk | 100 reads, 3 SQL reads total |
| Benchmark quote requests during those reads | No market desk | 1 request for 3 indices |
| Market desk model calls | No market desk | 0 |
| Review signal precision in the seeded case | Not applicable | 4 expected signals, 0 unexpected |
| Desk payload | No market desk | 7,316 bytes for 20 holdings |
| Warm desk read latency, measured locally | Not measured | p50 0.14 ms, p95 0.25 ms |
| Embedding inputs, 30 distinct texts repeated 4 times | 3 batch requests, 120 texts | 1 request, 30 texts |
| Estimated embedding input tokens | 900 | 225, 75% fewer |
| Repeated warm-cache embedding reads | Per-input lookups | 1 bulk query |

Run the reproducible benchmark with python -m evals.desk_efficiency. Synthetic data, a local Windows SQLite run, and mocked responses make the results a code-path efficiency check. Latencies do not predict production network time. The review test checks expected decisions in its seeded scenario, not their future investment returns. Thesis review signals expire after 30 days without an updated status.

The existing broader evaluation suite also ran against the currently configured local database. It reported push classification at 15% on the tuning set and 5% on the blind set, 10% exact match on results extraction, and 0% thesis impact agreement. The guidance and copilot checks passed their stated tests. Those labeled filing IDs mostly resolve to different rows in this database than the CSV symbols and titles: only 3/40 tuning rows and 1/20 holdout rows matched filing identities. These scores therefore do not validate current model quality. Rebuild the matching labeled filing corpus before using the wider suite to tune classifiers.

After the original local-database evaluation, the filing classifier was improved and a separate content-based rule evaluation was added. It reads category, subcategory, subject and summary directly from each labeled CSV row, so its results do not depend on live database filing IDs or model calls.

| Rule classifier metric | Before, tuning (n=40) | After, tuning (n=40) | Before, holdout (n=20) | After, holdout (n=20) |
|---|---:|---:|---:|---:|
| Classification accuracy | 70% | 90% | 100% | 100% |
| Macro F1 | Not measured | 0.948 | Not measured | 1.000 |
| Material-filing recall at review priority | 2/4 (50%) | 4/4 (100%) | 2/2 (100%) | 2/2 (100%) |
| Review-priority precision | Not measured | 25% | Not measured | 33% |

The revised rules raise tuning accuracy by 20 percentage points and material-filing recall by 50 points while maintaining holdout accuracy and recall. Four tuning rows remain misclassified, all labeled non-material. The small holdout limits confidence in generalisation. Run `python -m evals.classifier_eval` to reproduce the after metrics. The before macro F1 and priority precision were not captured, so they are marked as not measured. The database-backed classifier and thesis scores above remain unverified until the labeled IDs are aligned with the active database.

## Retention and scheduled jobs

python -m finn.maintenance previews cleanup. python -m finn.maintenance --apply --files-only prunes the local PDF download cache. The policy keeps PDFs up to 30 days when the cache remains below 256 MiB and otherwise removes the oldest eligible files first. A fresh file is left alone for an hour so an active download can finish. The app scheduler runs this cleanup daily. Windows installs can also create the FINN PDF Cache Retention daily task. This workspace's cache was reduced by 2,021,247,245 bytes (1.88 GiB) across 373 PDFs. Parsed page text remains in the database, and a source PDF is fetched again when a reader needs it.

python -m finn.maintenance --apply --db-only prunes ingestion logs older than 90 days, LLM usage logs and model cache entries older than 180 days, stale quota markers older than 7 days, and finished research jobs older than 45 days. The GitHub Actions retention job runs nightly for database rows. The database scheduler does not delete primary filings, prices, reports, evidence or portfolio history. The maintenance command defaults to a dry run.

Public GitHub Actions job records showed the latest failed scheduled run stopping at demo snapshot export, and older runs failing during migrations. The ingest workflow now skips snapshot export, validates the database secret before migrations, coordinates database work through a shared concurrency group and database advisory transaction lock, and bounds failed-connection timeouts. Migration errors remain visible in the job log. Nightly LLM precomputation and ten-minute hosting pings require explicit Actions variables. One local migration was verified at Alembic head. The historical job logs were not accessible publicly for full exception text. CI must still verify the remote database migrations against its configured Neon credentials.

| Today | Holdings | Research | Alerts |
|---|---|---|---|
| ![Today](docs/screenshots/01-today.png) | ![Holdings](docs/screenshots/03-holdings.png) | ![Research](docs/screenshots/04-research-home.png) | ![Alerts](docs/screenshots/05-alerts.png) |

---

## 1. The problem

A retail or HNI investor with 15–20 stocks cannot read every exchange filing, results release and earnings call. The ones that matter are buried among routine filings, and the useful question is not "what is the price?" but **"has anything happened that changes why I own this?"**

The brief asks for two things:

- **Push:** proactively surface what matters from a portfolio's filings and events, in a digest the user controls, with results summarised properly, management changes explained, and everything else triaged.
- **Pull:** on demand, research any NSE ticker from primary sources only (annual reports and earnings-call transcripts) and show **what management promised versus what it delivered** over recent quarters.

FINN is built around one idea: **a holding is a thesis, and a filing is evidence for or against it.**

## 2. Principles

1. **Python does all the maths. The LLM only reads and writes.** Growth rates, margins, credibility scores and guidance drift are computed in code, and the card says so ("computed in code, *derived").
2. **Every fact carries its source.** Each claim links to a document, page and quote, checked against the source text. If it cannot be verified, it is not shown. Missing data reads "Not in sources", never a guess.
3. **Primary documents only.** Annual reports, earnings-call transcripts and exchange filings. No broker opinions, no news sentiment.
4. **No advice.** No buy, sell or hold language, no price targets, no execution. The About screen states this.
5. **Documents are data, not instructions.** Text inside a filing can never change FINN's behaviour.
6. **Fail soft.** If a source is down, FINN shows the last good copy with a clear notice instead of an error.

### System architecture at a glance

```
 Filings (BSE/NSE) · Prices · Earnings calls · Annual reports
                          │
                          ▼
   Ingest: fallback chain per source, circuit breakers, validate, never delete
                          │
                          ▼
   Specialised agents, all through one model router
   triage · results · people (+ web bio) · governance · thesis · promises
   analyst · devil's advocate · deep dives · copilot
                          │
                          ▼
   Verify: quote matches its page, every number is in the sources
                          │
                          ▼
   Python computes: QoQ/YoY, margins, credibility, guidance drift, alert rules
                          │
                          ▼
   You: Today feed · Alerts + push · Research · Ask
```

- **One way in for data:** every source has a fallback chain and a circuit breaker; rows are validated and never deleted.
- **One way to the model:** every agent goes through the router (tier per task, cache, timeout, fallback, cost log).
- **Small, single-purpose agents:** each reads one kind of document and returns a strict schema; cheap models read, a strong model only writes over verified data.
- **Verify before showing:** quotes must match their page, numbers must appear in the sources, or the item is dropped.
- **Code computes, agents describe:** every figure on screen is calculated in Python, never by a model.

## 3. Push: FINN watches for you

### Today: an inbox you can finish
![Today](docs/screenshots/01-today.png)

- **Portfolio pulse:** one tile per holding with the day's move and a thesis status bar (**Intact / Watch / At risk**). A dot marks holdings with something new.
- **Needs attention:** only the filings that matter, ranked by priority. Routine filings are folded into one line ("1 routine filings") so the screen can reach zero.
- **Window picker (24h by default):** choose how far back the digest looks. Options include 24h, 3d, 7d, 30d, a custom range, or "since I last checked".
- **Upcoming events strip:** e.g. an analyst/investor meet scheduled for a holding.
- **Replay a past date** and **Mark as my last check** let you rewind the feed or reset your "since I last checked" marker.

### Results cards
![Results card](docs/screenshots/02-results-card.png)

Revenue, EBITDA, PBT and PAT for the quarter with **QoQ and YoY** change, in ₹ crore, computed in code. Derived figures are starred. Each card links to **Evidence** (the quote and page), the original **Filing**, and **Dig deeper**. The (i) icon answers "Why am I seeing this?".

### Holdings and thesis status
![Holdings](docs/screenshots/03-holdings.png)

Each holding has a thesis status that changes when a **breaker event** occurs. Examples visible in the demo: a key management resignation moves CAMS to *At risk*, and a quality-lapse report moves SUNPHARMA to *At risk*. Senior exits, pledge changes and insolvency orders move holdings to *Watch*. You can add or remove holdings by NSE symbol. Removing one hides it from Today and Alerts but keeps its history.

### Alerts
![Alerts](docs/screenshots/05-alerts.png)

- **Configurable rules:** volume above N× the 20-day average, price move beyond ±N%, and alert types (results, management change, governance, new or dropped promises, peer filings).
- **Price alerts in context:** "up 12.0% (5.5σ), a normal day is ±1.9%, NIFTY +1.7%". A move is judged against the stock's own normal range and the market, not a fixed percent.
- **Volume alerts with numbers:** shares traded vs the average, and rupees traded per day, with a chart on demand.
- **Management-change alerts:** who, what role, appointed or ceased.
- **Peer read-across:** a peer's results flagged against your holding (e.g. a peer's filing → the holding it informs).
- **Delivery:** in-app Alerts tab plus Web Push notifications, with a "Send a test" button. On iPhone, add FINN to the Home Screen first.

## 4. Pull: FINN researches for you

![Research](docs/screenshots/04-research-home.png)

Type any NSE ticker, including companies you do not own, or tap a holding. FINN builds a **promise ledger** from the last 8 earnings calls and 2 annual reports.

### Live pipeline
![Pipeline](docs/screenshots/06-research-running.png)

Eight visible steps with timings: finding documents, fetching documents, reading transcripts, extracting promises and facts, verifying quotes, matching promises to results, writing the verdict, checking numbers.

### Management credibility
![Credibility](docs/screenshots/07-credibility.png)

A 0–100 credibility score, shown with its basis ("9 of 51 promises matured") and a **vagueness** percentage. The chart shows how many promises were made each quarter and how they resolved: **delivered, partial, missed, pending, unverifiable**. A "View as table" link is on every chart.

### The ledger
![Ledger](docs/screenshots/08-ledger.png)

Every promise is shown as who said it, when, the target and period, the actual outcome and a verdict. Example from HAL: revenue growth guided at 8% to 10% for FY26 against 7% actual is marked **Missed**. Tabs: **Ledger**, **Bull | Bear**, **Go deeper**.

### Guidance drift
![Guidance drift](docs/screenshots/09-guidance-drift.png)

How a target moved across calls, for example revenue-growth guidance raised from 6.0% to 7.5%, with the quarter of each change.

### Business snapshot, named risks and receipt
Plain-language business description and the risks management itself names. Each report ends with a **receipt**: sources used, time taken, cost, and the number of unverified claims (target: 0).

### Ask about this company
An "Ask about HAL…" bar answers questions using only that company's sources, with citations.

## 5. How it works

```
 BSE / NSE filings ─┐
 Earnings calls     ├─► ingest (multi-source, circuit breaker) ─► Postgres
 Annual reports    ─┘                                              │
 Prices (yfinance → bhavcopy fallback)                             ▼
                                         classify & extract ─► verify (quote + page match)
                                                                   │
                                  Python computes: QoQ/YoY, credibility, drift, alerts
                                                                   │
                                                                   ▼
                                   FastAPI ─► installable mobile PWA + Web Push
```

- **Ingest:** scheduled runs with fallbacks per source, a circuit breaker, and a visible "Data updated … ago" status. If a source fails, the app shows the last good copy.
- **Extraction:** the LLM reads documents and returns structured JSON. Quotes are fuzzy-matched back to the page text, and anything that does not match is dropped.
- **Scoring:** credibility is recency-weighted and only counts matured, verifiable promises. Vague promises are reported separately rather than counted as misses.
- **Cost and speed:** cheap model for classification, stronger model for research, responses cached by input hash. A research run in the demo took about 56 s and cost about $0.03.

**Stack:** Python, FastAPI, Postgres (Neon), Gemini models behind one router, an installable web app with Web Push, hosted on Render.

### Architecture overview: specialised agents

FINN is not one large prompt. Each part of the job is handled by a **specialised agent** with one responsibility, its own versioned prompt (`finn/llm/prompts/`), a strict output schema, and the cheapest model tier that can do the job. Every agent calls the model only through the **model router** (`finn/llm/router.py`). The router is the single entry point: it maps each task to a tier, caches on a sha256 of model, prompt and inputs, enforces a timeout, falls back to the next model and records why, and logs tokens, cost and latency for every call. All arithmetic stays in plain Python outside the agents.

| Agent | What it does | Tier |
|---|---|---|
| **Filing triage** (`classify`, `one_liner`) | Types every new exchange filing and writes its one-line summary; keyword rules decide first, the model only labels what they can't | cheap |
| **Results reader** (`results_extract`) | Reads the P&L table from the results PDF, with page and quote; a deterministic parser and BSE's own figures cross-check it | cheap |
| **People agent** (`mgmt_extract`, `bio_extract`) | Who joined or left, which role, effective date and stated reason; then a short web-searched background of each senior person with sources | cheap |
| **Governance agent** (`governance_extract`) | Flags auditor changes, pledges, related-party deals and regulatory actions, each with its quote | cheap |
| **Thesis guardian** (`thesis_impact`, `thesis_draft`) | Judges whether a filing supports, threatens or doesn't touch a holding's thesis, and drafts a thesis from management's own claims | cheap / strong |
| **Promise extractor** (`promise_extract`, `actuals_extract`, `facts_extract`) | Pulls every forward-looking promise and the later reported actuals from earnings calls and annual reports | cheap |
| **Research analyst** (`synthesis`) | Writes the verdict, bull and bear cases from the verified ledger JSON only | strong |
| **Devil's advocate** (`devils_advocate`) | Writes the strongest counter-argument to the research verdict, in parallel with the analyst | strong |
| **Deep-dive agents** (`deep_extract`, `dodge_label`, `deep_explain`) | Cash quality, balance sheet, dodge detector, worry map, fine print and the other deep dives | cheap / strong |
| **Copilot** (`copilot_step`, `copilot_answer`) | A tool-using agent: plans which of FINN's own documents to search, then answers with a citation on every sentence, or "Not in sources" | cheap / strong |

Around the agents, deterministic code does the rest: the **ingest** chain (BSE → NSE → fallbacks, circuit breakers), the **alert engine** (volume, price and filing rules), and the **verifier**, which drops any quote that doesn't match its page and any number the sources don't contain.

## 6. Demo portfolio

20 NSE holdings across banks and financials, IT, consumer, industrials, defence, electronics, pharma/healthcare and auto, plus research-only companies to test Pull on stocks you don't own.

## 7. Run locally

```bash
git clone https://github.com/Vaibhav0056/ENAM-Holdings.git && cd ENAM-Holdings
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env        # set DATABASE_URL, DATABASE_URL_UNPOOLED and GEMINI_API_KEY
python tasks.py setup       # migrate the database, then seed companies and alert rules
python tasks.py serve       # or: uvicorn api:app --port 8000
```

Open http://localhost:8000. `python tasks.py test` runs the unit tests and `python -m evals.run` the evaluations.

## 8. Design

- **Icons:** [Lucide](https://lucide.dev) (ISC licence, in `vendor/lucide/LICENSE`), shipped as one inline SVG sprite (`static/icons.svg`, about 7 KB) with only the icons FINN uses. They are drawn in `currentColor` with a 1.75 stroke at 16, 20 or 24 px. Each alert type has its own icon (results, management change, governance, M&A, volume, price up or down, peer read-across, promises, insolvency). Thesis status and promise verdicts always show an icon together with the text label and colour.
- **Company logos:** FINN shows a logo from `static/logos/<SYMBOL>.svg|png|webp` when one is bundled. Otherwise it shows a **monogram tile**: the first two letters of the symbol on a muted colour derived from the symbol. Every company, including ones you add later and research-only tickers, always has a mark, and there are never broken images. No logo is downloaded from the web (see `static/logos/README.txt`).
- **Small visuals:** 30-day price sparklines on the pulse tiles and holdings rows, small QoQ/YoY bars on results cards, and a ring next to the credibility score. All are inline SVG built from FINN's own stored data, and each keeps a text equivalent.
- **No external requests:** the app loads nothing from third-party hosts at runtime (no CDNs, web fonts or hotlinked images). Everything is served from FINN's own origin, so it renders fully with all third-party traffic blocked.

## 9. Limits (stated honestly)

- Decision support only. Not investment advice.
- Coverage depends on what exchanges publish. Image-only PDFs may not be readable, and those items are labelled rather than guessed.
- Promises with no measurable target are shown as "unverifiable" and excluded from the credibility score.
- Free-tier hosting can cold-start; a keep-awake ping is used during evaluation.

## 10. Credits

UI components adapted from free MIT-licensed kits (Pines, HyperUI, TailAdmin); icons from Lucide (ISC). Licences are in `vendor/`.

Company names and logos belong to their respective owners and are used only to identify the companies.
