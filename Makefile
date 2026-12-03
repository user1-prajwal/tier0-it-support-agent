.PHONY: up down migrate lint test test-unit ingest eval seed leakage ablation gate live-check e2e eval-clean review rewrite-exp

up:
	docker compose up -d --build --wait

down:
	docker compose down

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