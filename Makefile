.PHONY: dev test lint security build up down logs validate-bank

dev:
	uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

test:
	pytest

lint:
	ruff check app tools tests

security:
	bandit -r app tools -q
	pip-audit -r requirements.txt

validate-bank:
	python tools/validate_bank.py data/curated_questions.jsonl data/imported_questions.jsonl

build:
	docker build --pull -t az104-study-hub:local .

up:
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f --tail=100
