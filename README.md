# SuccessionScout — Retiring-Owner Off-Market Acquisition & Signal Engine

> **In Plain English:** Private equity searchers and B2B roll-ups hunt for profitable 30+ year-old local businesses whose owners are quietly preparing to retire — long before a broker lists them. **SuccessionScout** replaces brittle spreadsheets and no-code zaps with a **code-first GTM data & AI signal pipeline** that merges federal SBA PPP loans, state corporate charters, DOL retirement filings, and live website/BBB reviews into a ranked Deal Radar with verbatim audit citations and one-click CRM dispatch.

`Python 3.12` · `Polars` · `DuckDB` · `Crawl4AI` · `Nace.AI Drex` · `FastAPI` · `Trigger.dev v3` · `Next.js 16` · `Tailwind CSS`

---

## 21-Second Launch Demo

![SuccessionScout 21-Second Launch Demo](docs/demo-preview.gif)

- **Full 1080p Video (with audio):** [brag-output/brag.mp4](brag-output/brag.mp4)
- **HD Poster Still:** [brag-output/brag.jpg](brag-output/brag.jpg)

---

## Live Deal Radar Workspace

### 1. Multi-Source Funnel & Ranked Deal Radar
Inspects resolved 30+ year targets, multi-stage entity resolution badges, DOL Form 5500 + SF headcounts with YoY delta, unforgiven PPP distress flags, and Nace.AI Drex signal probabilities.

![Deal Radar Workspace](docs/deal-radar.png)

### 2. Verbatim Evidence & CRM Activation Drawer
Clicking any company opens its full provenance trail: deterministic 4-pillar Readiness Score breakdown, multi-source registry keys (PPP / Comptroller / DOL 5500), highest-signal verbatim quotes (`drex-max-v1.2`), and citation-grounded Email + Lob direct-mail JSON dispatch.

![Evidence & Activation Drawer](docs/evidence-drawer.png)

---

## Four Engineering Failures Solved (Live TX NAICS 238220 Benchmark)

| Engineering Failure | Fragile Prototype Root Cause | SuccessionScout Code Fix & Verified Result |
|---|---|---|
| **1. 69% Headcount Drop-Off** | Queried only DOL Form 5500-SF, missing companies with >=100 participants and mishandling terminated/welfare filings | Ingested **both** DOL Form 5500 Full (`32,020` TX rows) and Form 5500-SF (`90,939` TX rows) across 2024–2025, filtered active pension plans, and computed YoY delta. **51.4% (142/276)** headcount coverage (`28` Form 5500 Full + `114` Form 5500-SF) vs **31.4% (85/271)** baseline (**+20.0pp** lift). |
| **2. Naive Joins Drop DBAs** | Punctuation-only stripping dropped corporate abbreviations, DBAs, and suite variations | 4-stage pipeline (legal/DBA/street normalization → exact state match → ZIP5/City + RapidFuzz `>= 0.85` + street-number blocking → Nace.AI Drex `0.78–0.88` arbiter `p >= 0.80`) resolved **276** 30+ yr entities from **1,016** PPP borrowers (`211` exact, `64` fuzzy ZIP+street, `1` Drex arbiter). |
| **3. Ignored PPP Distress** | Discarded unforgiven PPP loan balances during target prioritization | Persisted `(primary_loan / 2.5) * 12` payroll, 25%–35% NAICS 238220 implied revenue range, and `>= 10%` unforgiven ratio flags — surfacing **4** distressed targets with **$2,348,830.04** combined unforgiven exposure. |
| **4. Zero Evidence Trail or CRM Loop** | Single ungrounded LLM prompt with no citations, refresh schedule, or CRM handoff | Snippet-level Drex inference across **25** live Crawl4AI dossiers (**119** clean verbatim citations stored across **16** targets; **207** HTTP 200 Drex calls at **161.3 ms** avg latency), stateful workflow (`new` -> `reviewed` -> `approved` -> `pushed_to_crm` -> `disqualified`), Email + Lob v1 JSON drafts, and idempotent CRM push logging. |

---

## System Architecture

```mermaid
flowchart LR
  SBA["SBA PPP FOIA 150k+ (1,219 TX 238220 loans)"] --> ER["Polars Streaming + 4-Stage Entity Resolution"]
  TX["TX Comptroller Active Charters (137,101 aged rows)"] --> ER
  DOL["DOL Form 5500 Full + SF (122,959 TX filings)"] --> ER
  ER -->|"Stage D: ambiguous 0.78-0.88"| DREX["Nace.AI Drex System One (drex-max-v1.2 + finance)"]
  ER --> DB["DuckDB Persistent Store (data/succession_scout.duckdb)"]
  CRAWL["Async Crawl4AI + BBB API + Yahoo Discovery"] -->|"119 verbatim snippets"| DREX
  DREX -->|"calibrated probabilities + audit log"| DB
  DB --> API["FastAPI REST + CRM/Lob Activation API (:8000)"]
  TRIG["Trigger.dev v3 Weekly Sweeps & Incremental Rescore"] --> API
  API --> UI["Next.js 16 Deal Radar UI (:3000)"]
```

---

## Top 5 Live Verified Acquisition Targets (TX NAICS 238220)

| Rank | Company | City, TX | Charter Age | Est. Payroll | DOL Headcount | Drex Classification & Key Signal | Score |
|---|---|---|---|---|---|---|---|
| **1** | **HOUK AIR CONDITIONING, INC** | Grand Prairie | `60.3y` | `$6.92M` | `377 (+50)` `dol_5500_full` | `prime_succession` · `P(strain)=0.802`, `26` BBB/web snippets | **52.7** |
| **2** | **CONSOLIDATED SERVICES OF NORTH AMERICA, LLC** | Houston | `46.0y` | `$5.06M` | `116 (+2)` `dol_5500_full` | `distressed_turnaround` · **`$1.02M` unforgiven PPP (`52%`)** | **51.1** |
| **3** | **MUELLER & WILSON INC** | San Antonio | `67.8y` | `$6.01M` | `23 (+2)` `dol_5500_full` | `8` verbatim web/BBB snippets · `1959` charter | **48.7** |
| **4** | **FOX & HEARN, INC** | Austin | `63.0y` | `$2.34M` | `41 (+7)` `dol_5500_sf` | `prime_succession` · `8` verbatim snippets · `1963` charter | **47.8** |
| **5** | **THE LEE THOMPSON CO.** | Houston | `65.8y` | `$2.43M` | `28 (-3)` `dol_5500_sf` | `already_transitioned` · `P(successor)=0.91` (negative filter verified) | **47.6** |

---

## GTM Engineering Capabilities Demonstrated

- **Deterministic Multi-Source Entity Resolution:** Polars lazy/streaming joins + custom corporate suffix & street normalization (`backend/pipeline/normalize.py`) + RapidFuzz ZIP/street blocking + Nace.AI Drex borderline arbitration (`backend/pipeline/entity_resolution.py`).
- **Calibrated Non-Generative Signal Scoring:** Uses Nace.AI Drex System One (`drex-max-v1.2` + `drex-max-finance`) for single-pass calibrated `noul` and `choice` probabilities with token/latency logging in `drex_audit_log` (`backend/services/drex_client.py`).
- **Resilient Scraping & Provenance:** Async Crawl4AI (Chrome channel) + BBB Customer Reviews API + Yahoo Search discovery (`backend/pipeline/crawler.py`) storing clean paragraph-level `evidence_snippets`.
- **Auditable Activation Loop:** Deterministic citation-grounded Email + Lob v1 physical letter JSON (`backend/services/outreach.py`) and deduplicated CRM/Webhook dispatch (`backend/services/crm_push.py`) orchestrated via Trigger.dev v3 (`trigger/src/trigger/`).

---

## Quick Start

### 1. Environment Setup
```bash
cp .env.example .env
# Add NACE_API_KEY to .env (required for Nace.AI Drex inference)
# Optional: GOOGLE_PLACES_API_KEY, SERPER_API_KEY, CRM_WEBHOOK_URL, HUBSPOT_ACCESS_TOKEN, LOB_API_KEY, TRIGGER_SECRET_KEY
```

### 2. Ingest, Resolve & Score Real Data (Any State / NAICS)
```bash
.venv/bin/python -m backend.pipeline.run_pipeline \
  --state TX --naics 238220 --min-loan 150000 --min-age 30 --crawl-limit 25
```

### 3. Run FastAPI + Next.js Deal Radar UI
```bash
# Terminal 1: FastAPI REST & Webhook API (port 8000)
.venv/bin/uvicorn backend.api.main:app --host 127.0.0.1 --port 8000

# Terminal 2: Next.js Deal Radar workspace (port 3000)
cd frontend && npm run dev
```
Open `http://127.0.0.1:3000` (API routes proxy automatically via Next.js `/api/*` rewrite, with interactive OpenAPI docs at `http://127.0.0.1:8000/docs`).

### 4. QA Verification Suite
```bash
.venv/bin/pytest -v
cd trigger && npx tsc --noEmit
cd frontend && npm run lint && npm run build
```
