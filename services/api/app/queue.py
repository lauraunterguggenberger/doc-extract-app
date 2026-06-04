import base64
import json

from redis.asyncio import Redis

from app.config import settings

_redis: Redis | None = None


async def get_redis() -> Redis:
    global _redis
    if _redis is None:
        _redis = Redis.from_url(settings.redis_url)
    return _redis


async def enqueue_job(job_id: str, payload: bytes, filename: str) -> None:
    redis = await get_redis()
    msg = json.dumps(
        {
            "job_id": job_id,
            "filename": filename,
            "payload_b64": base64.b64encode(payload).decode("ascii"),
        }
    )
    await redis.rpush(settings.job_queue_key, msg)
