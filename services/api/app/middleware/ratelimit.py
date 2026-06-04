import time
from typing import Annotated

from fastapi import Depends, HTTPException
from redis.asyncio import Redis

from app.queue import get_redis


class RateLimiter:
    def __init__(self, redis: Redis, capacity: int = 60, refill_per_sec: float = 1.0) -> None:
        self.redis = redis
        self.capacity = capacity
        self.refill = refill_per_sec

    async def check(self, key_id: int) -> None:
        bucket_key = f"ratelimit:{key_id}"
        now = time.time()
        state = await self.redis.hgetall(bucket_key) or {}
        tokens = float(state.get(b"tokens", self.capacity))
        last = float(state.get(b"last", now))
        tokens = min(self.capacity, tokens + (now - last) * self.refill)
        if tokens < 1:
            raise HTTPException(status_code=429, detail="rate limited")
        tokens -= 1
        await self.redis.hset(bucket_key, mapping={"tokens": tokens, "last": now})
        await self.redis.expire(bucket_key, 3600)


async def get_rate_limiter(redis: Annotated[Redis, Depends(get_redis)]) -> RateLimiter:
    return RateLimiter(redis)
