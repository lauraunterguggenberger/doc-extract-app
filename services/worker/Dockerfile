FROM python:3.12-slim-bookworm AS builder
WORKDIR /app
RUN pip install --no-cache-dir uv
COPY pyproject.toml ./
COPY worker/ ./worker/
RUN uv pip install --system --no-cache ".[dev]"

FROM python:3.12-slim-bookworm
RUN useradd -m -u 1000 -s /bin/sh app
WORKDIR /app
COPY --from=builder /usr/local/lib/python3.12 /usr/local/lib/python3.12
COPY --from=builder /usr/local/bin /usr/local/bin
COPY --chown=app:app worker/ /app/worker/
COPY --chown=app:app tests/ /app/tests/
COPY --chown=app:app pyproject.toml /app/
USER app
CMD ["python", "-m", "worker.main"]
