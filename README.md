# doc-extract-api

PDF/image → structured JSON, behind a metered HTTP API. Async workers, Stripe-billed.

## Architecture

```
client ──▶ nginx ──▶ api (FastAPI) ──▶ redis (queue) ──▶ worker
                          │                                  │
                          ▼                                  ▼
                       postgres ◀────────────────── postgres
                          ▲
                          │
                       minio (S3-compatible object store)
```

## Quickstart

```bash
cp .env.example .env
docker compose up --build
# create a dev API key (one-off)
docker compose exec postgres psql -U docextract -d docextract -c \
  "INSERT INTO api_keys (key_hash, label) VALUES ('REPLACE_WITH_HASH','dev');"
curl -H "X-API-Key: dev-key" -F "file=@sample.pdf" http://localhost/extract
```

## Layout

- `services/api/` — FastAPI HTTP layer
- `services/worker/` — extraction workers (Phase 0 stub; Phase 1+ adds pdfplumber/OCR/VLM strategies)
- `services/nginx/` — reverse proxy
- `docs/` — `ARCHITECTURE.md` + `rfcs/`

## Dev

```bash
make up          # boot stack
make logs        # tail
make test        # run tests in containers
make fmt         # ruff format
make lint        # ruff check
make down        # stop
```

## Env vars

See `.env.example`. Required for prod: `DATABASE_URL`, `REDIS_URL`, `S3_*`, `STRIPE_API_KEY`, `API_KEY_SALT`.

## Roadmap

- **Phase 0** (this scaffold): Compose stack boots; stub extraction; API + queue + DB wired.
- **Phase 1**: real extraction strategies, schema-guided output, content-hash cache, Prom+Grafana, Stripe metering, dashboard.
- **Phase 2+**: see top-level project plan.
