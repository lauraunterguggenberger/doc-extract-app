import hashlib
from typing import Annotated

from fastapi import Depends, HTTPException, Security
from fastapi.security import APIKeyHeader
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db import get_session
from app.models import ApiKey

api_key_security = APIKeyHeader(
    name="X-API-Key",
    auto_error=False,
    description="Bearer-style API key issued for your account.",
)


def hash_key(raw: str) -> str:
    return hashlib.sha256((settings.api_key_salt + raw).encode()).hexdigest()


async def require_api_key(
    x_api_key: Annotated[str | None, Security(api_key_security)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> int:
    if not x_api_key:
        raise HTTPException(status_code=401, detail="missing X-API-Key")
    digest = hash_key(x_api_key)
    result = await session.execute(select(ApiKey).where(ApiKey.key_hash == digest))
    key = result.scalar_one_or_none()
    if key is None:
        raise HTTPException(status_code=401, detail="invalid api key")
    return key.id
