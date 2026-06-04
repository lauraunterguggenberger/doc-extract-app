from __future__ import annotations

import os

# Override env BEFORE worker imports so the module-level engine + QUEUE_KEY pick up test config.
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("REDIS_URL", "redis://fake")
os.environ.setdefault("JOB_QUEUE_KEY", "test:jobs")

import fakeredis.aioredis  # noqa: E402
import pytest_asyncio  # noqa: E402


@pytest_asyncio.fixture
async def fake_redis():
    r = fakeredis.aioredis.FakeRedis()
    yield r
    await r.aclose()
