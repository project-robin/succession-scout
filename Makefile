.PHONY: install test pipeline api frontend trigger-check qa

install:
	uv venv .venv --python 3.12
	uv pip install --python .venv/bin/python -e .
	cd frontend && npm install
	cd trigger && npm install

test:
	.venv/bin/pytest -v

pipeline:
	.venv/bin/python -m backend.pipeline.run_pipeline --state TX --naics 238220 --min-loan 150000 --min-age 30 --crawl-limit 25

api:
	.venv/bin/uvicorn backend.api.main:app --host 127.0.0.1 --port 8000 --reload

frontend:
	cd frontend && npm run dev

trigger-check:
	cd trigger && npx tsc --noEmit

qa:
	.venv/bin/pytest -v
	cd trigger && npx tsc --noEmit
	cd frontend && npm run build
