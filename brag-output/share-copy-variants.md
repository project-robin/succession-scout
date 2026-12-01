# Share Copy & Resume Bullets: SuccessionScout

## Canonical Post (LinkedIn / X / Discord)
Introducing SuccessionScout: a code-first GTM Signal Engine that resolves SBA PPP, Texas Comptroller, and DOL Form 5500 filings in Polars and DuckDB, scores retiring-owner signals with Nace.AI Drex in 161ms, and ships verbatim citations directly to CRM. Built with Python, Polars, DuckDB, Crawl4AI, FastAPI, Trigger.dev, and Next.js.

## Technical X / LinkedIn Thread Starter
Most off-market lead lists fail silently in the data layer: exact string joins drop DBAs, Form 5500-SF alone misses >=100-employee operators, unforgiven PPP exposure goes unscored, and generic LLM prompts return zero citations.

I built SuccessionScout to solve all four in code:
- 4-stage entity resolution (Polars + RapidFuzz + Drex arbiter) across 1,016 TX HVAC PPP borrowers and 137K+ corporate charters
- +20.0pp headcount coverage lift (51.4% vs 31.4% baseline) by combining DOL Form 5500 Full + 5500-SF
- $2.35M in unforgiven PPP distress surfaced automatically
- 207 calibrated Nace.AI Drex forward passes (161ms avg) backing every target with verbatim web/BBB citations and idempotent CRM/Lob drafts

## Resume Bullet Options (GTM Engineer / AI RevOps)
- Architected **SuccessionScout**, a code-first GTM signal engine (Python, Polars, DuckDB, FastAPI, Next.js, Trigger.dev v3) performing 4-stage entity resolution across SBA PPP, TX Comptroller (137K rows), and DOL Form 5500/5500-SF (123K rows) datasets, lifting verified headcount coverage by **+20.0pp** (`51.4%` vs `31.4%` baseline).
- Engineered an asynchronous web/review intelligence pipeline (Crawl4AI + BBB/Yahoo search) paired with calibrated **Nace.AI Drex** (`drex-max-v1.2`, `drex-max-finance`) scoring across 207 forward passes (`161ms` avg latency), capturing 119 verbatim citations with zero-hallucination evidence trails.
- Built a stateful Deal Radar workspace (Next.js App Router, Tailwind CSS) and idempotent CRM/direct-mail dispatch layer (HubSpot/Webhook + Lob v1 JSON + Trigger.dev weekly incremental sweeps) with `canonical_entity_id` deduplication.
