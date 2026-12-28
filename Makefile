.PHONY: demo smoke up down migrate lint test test-unit ingest eval seed leakage ablation gate live-check e2e eval-clean review actions rewrite-exp citations report

up:
	docker compose up -d --build --wait

down:
	docker compose down

# One command from a clean clone (needs Docker, make and openssl; nothing is installed on the host).
# Everything runs inside the containers. Safe to run again: migrations, seeding and ingestion
# only add what is missing.
demo: .env
	docker compose up -d --build --wait db
	docker compose run --rm app alembic upgrade head
	docker compose run --rm app python -m app.db.seed
	docker compose run --rm app python -m app.ingest.cli corpus
	docker compose run --rm app python -m app.warmup
	docker compose up -d --build --wait
	@echo "Open http://localhost:8000/  (users: alice, bob, carol, dave @demo.local; password: DEMO_PASSWORD in .env)"
	@echo "For answers, set LLM_PROVIDER=groq and your own GROQ_API_KEY in .env, then run: docker compose up -d"

# Creates .env with random secrets. It never overwrites an existing .env.
.env:
	cp .env.example .env
	sed -i "s/change-me/$$(openssl rand -hex 16)/g; s/generate-with-openssl-rand-32/$$(openssl rand -hex 32)/" .env
	@echo "Created .env with random secrets. Add your own GROQ_API_KEY later if you want answers."

migrate:
	alembic upgrade head

lint:
	ruff check .

test-unit:
	LLM_PROVIDER=fake pytest tests/unit

test:
	LLM_PROVIDER=fake pytest

ingest:
	python -m app.ingest.cli corpus

eval:
	python -m eval.run_eval $(ARGS)

seed:
	python -m app.db.seed

leakage:
	python -m eval.run_leakage

ablation:
	python -m eval.run_ablation $(ARGS)

gate:
	python -m eval.run_gate $(ARGS)

live-check:
	python -m eval.live_check $(ARGS)

e2e:
	python -m eval.run_e2e $(ARGS)

eval-clean:
	python -m eval.run_e2e --clean-cache

review:
	python -m eval.review_e2e $(ARGS)

actions:
	python -m eval.run_actions $(ARGS)

rewrite-exp:
	python -m eval.run_rewrite $(ARGS)


# .PHONY: up down lint test

# up:
# 	docker compose up -d --wait

# down:
# 	docker compose down

# lint:
# 	ruff check .

# test:
# 	LLM_PROVIDER=fake pytest
# Checks a running demo from the outside. Same script CI runs.
smoke:
	bash scripts/smoke.sh

citations:
	python -m eval.citations $(ARGS)

report:
	python -m eval.report
