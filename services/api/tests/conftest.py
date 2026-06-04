from __future__ import annotations

import os

# Override env BEFORE app imports so the module-level engine and Settings pick up the test config.
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("REDIS_URL", "redis://fake")
os.environ.setdefault("API_KEY_SALT", "test-salt")
os.environ.setdefault("JOB_QUEUE_KEY", "test:jobs")

import fakeredis.aioredis  # noqa: E402
import pytest_asyncio  # noqa: E402
from httpx import ASGITransport, AsyncClient  # noqa: E402
from sqlalchemy.ext.asyncio import (  # noqa: E402
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.db import Base, get_session  # noqa: E402
from app.main import app  # noqa: E402
from app.middleware.auth import hash_key  # noqa: E402
from app.models import ApiKey  # noqa: E402
from app.queue import get_redis  # noqa: E402


@pytest_asyncio.fixture
async def engine():
    eng = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with eng.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield eng
    await eng.dispose()


@pytest_asyncio.fixture
async def sessionmaker_(engine):
    return async_sessionmaker(engine, expire_on_commit=False)


@pytest_asyncio.fixture
async def session(sessionmaker_) -> AsyncSession:
    async with sessionmaker_() as s:
        yield s


@pytest_asyncio.fixture
async def fake_redis():
    r = fakeredis.aioredis.FakeRedis()
    yield r
    await r.aclose()


@pytest_asyncio.fixture
async def api_key(session):
    raw = "test-api-key-123"
    key = ApiKey(key_hash=hash_key(raw), label="test")
    session.add(key)
    await session.commit()
    await session.refresh(key)
    return raw, key.id


@pytest_asyncio.fixture
async def client(sessionmaker_, fake_redis, monkeypatch):
    async def _get_session():
        async with sessionmaker_() as s:
            yield s

    async def _get_redis():
        return fake_redis

    # enqueue_job() uses the module-level _redis cache directly (not via Depends),
    # so we patch it here too.
    monkeypatch.setattr("app.queue._redis", fake_redis)

    app.dependency_overrides[get_session] = _get_session
    app.dependency_overrides[get_redis] = _get_redis

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c

    app.dependency_overrides.clear()
