.PHONY: up down logs test fmt lint shell-api shell-worker

up:
	docker compose up --build

down:
	docker compose down

logs:
	docker compose logs -f --tail=200

test:
	docker compose run --rm api pytest
	docker compose run --rm worker pytest

fmt:
	docker compose run --rm api ruff format .
	docker compose run --rm api ruff check --fix .

lint:
	docker compose run --rm api ruff check .

shell-api:
	docker compose exec api /bin/sh

shell-worker:
	docker compose exec worker /bin/sh
