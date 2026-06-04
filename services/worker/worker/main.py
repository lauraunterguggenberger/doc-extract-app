from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
from datetime import datetime, timezone

from redis.asyncio import Redis
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("worker")


DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+asyncpg://docextract:devpassword@postgres:5432/docextract",
)
REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379/0")
QUEUE_KEY = os.getenv("JOB_QUEUE_KEY", "doc-extract:jobs")


engine = create_async_engine(DATABASE_URL, pool_pre_ping=True)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


async def extract(payload: bytes, filename: str) -> dict:
    # Phase-0 stub. Phase 1 plugs in pdfplumber/OCR/VLM strategies via app.strategies.
    await asyncio.sleep(1)
    return {"filename": filename, "byte_length": len(payload), "fields": {}}


async def update_job(
    job_id: str,
    *,
    status: str,
    result: dict | None = None,
    error: str | None = None,
) -> None:
    async with SessionLocal() as session:
        await session.execute(
            text(
                "UPDATE jobs SET status=:status, result=:result, error=:error, "
                "updated_at=:now WHERE id=:id"
            ),
            {
                "status": status,
                "result": json.dumps(result) if result is not None else None,
                "error": error,
                "now": datetime.now(timezone.utc),
                "id": job_id,
            },
        )
        await session.commit()


async def process_one(redis: Redis) -> None:
    msg = await redis.blpop([QUEUE_KEY], timeout=5)
    if msg is None:
        return
    _, raw = msg
    data = json.loads(raw)
    job_id = data["job_id"]
    payload = base64.b64decode(data["payload_b64"])
    log.info("processing job=%s file=%s bytes=%d", job_id, data["filename"], len(payload))
    try:
        await update_job(job_id, status="running")
        result = await extract(payload, data["filename"])
        await update_job(job_id, status="succeeded", result=result)
        log.info("done job=%s", job_id)
    except Exception as exc:
        log.exception("job failed: %s", job_id)
        await update_job(job_id, status="failed", error=str(exc))


async def main() -> None:
    redis = Redis.from_url(REDIS_URL)
    log.info("worker started; consuming %s", QUEUE_KEY)
    while True:
        try:
            await process_one(redis)
        except Exception:
            log.exception("worker loop error; sleeping")
            await asyncio.sleep(2)


if __name__ == "__main__":
    asyncio.run(main())
