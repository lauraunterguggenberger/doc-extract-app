import pytest
from fastapi import HTTPException

from app.middleware.ratelimit import RateLimiter


async def test_allows_under_capacity(fake_redis):
    rl = RateLimiter(fake_redis, capacity=5, refill_per_sec=1.0)
    for _ in range(5):
        await rl.check(key_id=1)


async def test_blocks_when_exhausted(fake_redis):
    rl = RateLimiter(fake_redis, capacity=2, refill_per_sec=0.0)
    await rl.check(key_id=1)
    await rl.check(key_id=1)
    with pytest.raises(HTTPException) as excinfo:
        await rl.check(key_id=1)
    assert excinfo.value.status_code == 429


async def test_buckets_are_per_key(fake_redis):
    rl = RateLimiter(fake_redis, capacity=1, refill_per_sec=0.0)
    await rl.check(key_id=1)
    # key_id=2 has its own bucket; should not be blocked.
    await rl.check(key_id=2)
    with pytest.raises(HTTPException):
        await rl.check(key_id=1)


async def test_refills_over_time(fake_redis, monkeypatch):
    fake_now = [1000.0]
    monkeypatch.setattr("app.middleware.ratelimit.time.time", lambda: fake_now[0])

    rl = RateLimiter(fake_redis, capacity=1, refill_per_sec=10.0)
    await rl.check(key_id=1)
    with pytest.raises(HTTPException):
        await rl.check(key_id=1)

    fake_now[0] = 1001.0  # 1 second later → +10 tokens, capped at 1
    await rl.check(key_id=1)


async def test_capacity_caps_refill(fake_redis, monkeypatch):
    fake_now = [1000.0]
    monkeypatch.setattr("app.middleware.ratelimit.time.time", lambda: fake_now[0])

    rl = RateLimiter(fake_redis, capacity=3, refill_per_sec=100.0)
    await rl.check(key_id=1)  # 2 left
    fake_now[0] = 9999.0  # huge gap, would refill ~900k tokens without cap
    # Should still respect capacity=3. So we can drain 3 more then block.
    await rl.check(key_id=1)
    await rl.check(key_id=1)
    await rl.check(key_id=1)
    with pytest.raises(HTTPException):
        await rl.check(key_id=1)
