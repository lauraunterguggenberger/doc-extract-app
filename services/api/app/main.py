from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, File, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session, init_db
from app.middleware.auth import require_api_key
from app.middleware.ratelimit import RateLimiter, get_rate_limiter
from app.models import Job, JobStatus
from app.queue import enqueue_job
from app.schemas import ExtractResponse, HealthResponse, JobResponse


@asynccontextmanager
async def lifespan(_: FastAPI):
    await init_db()
    yield


app = FastAPI(
    title="doc-extract API",
    description=(
        "Upload PDFs or images for async extraction; poll job status until complete. "
        "Authenticate with `X-API-Key` on protected routes (use **Authorize** in Swagger UI)."
    ),
    version="0.0.1",
    lifespan=lifespan,
    swagger_ui_parameters={"persistAuthorization": True},
)


@app.get("/health", response_model=HealthResponse, tags=["meta"])
async def health() -> HealthResponse:
    return HealthResponse(status="ok")


@app.post(
    "/extract",
    response_model=ExtractResponse,
    tags=["extraction"],
    summary="Enqueue a document for extraction",
)
async def extract(
    file: Annotated[UploadFile, File(..., description="PDF or image to extract")],
    api_key_id: Annotated[int, Depends(require_api_key)],
    rl: Annotated[RateLimiter, Depends(get_rate_limiter)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> ExtractResponse:
    await rl.check(api_key_id)
    job_id = str(uuid.uuid4())
    job = Job(
        id=job_id,
        api_key_id=api_key_id,
        filename=file.filename or "upload",
        status=JobStatus.queued,
    )
    session.add(job)
    await session.commit()
    payload = await file.read()
    await enqueue_job(job_id, payload, file.filename or "upload")
    return ExtractResponse(job_id=job_id, status=job.status.value)


@app.get(
    "/jobs/{job_id}",
    response_model=JobResponse,
    tags=["extraction"],
    summary="Get extraction job status and result",
)
async def get_job(
    job_id: str,
    api_key_id: Annotated[int, Depends(require_api_key)],
    session: Annotated[AsyncSession, Depends(get_session)],
) -> JobResponse:
    result = await session.execute(
        select(Job).where(Job.id == job_id, Job.api_key_id == api_key_id)
    )
    job = result.scalar_one_or_none()
    if job is None:
        raise HTTPException(status_code=404, detail="job not found")
    return JobResponse(
        job_id=job.id,
        status=job.status.value,
        filename=job.filename,
        result=job.result,
        error=job.error,
    )
