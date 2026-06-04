import uuid

from sqlalchemy import select

from app.models import ApiKey, Job, JobStatus


def test_job_status_values():
    assert JobStatus.queued.value == "queued"
    assert JobStatus.running.value == "running"
    assert JobStatus.succeeded.value == "succeeded"
    assert JobStatus.failed.value == "failed"


def test_job_status_str_compat():
    # JobStatus inherits from str so endpoint serializers can compare directly.
    assert JobStatus.queued == "queued"


async def test_api_key_persists_with_timestamps(session):
    key = ApiKey(key_hash="x" * 64, label="ci")
    session.add(key)
    await session.commit()
    await session.refresh(key)
    assert key.id is not None
    assert key.created_at is not None
    assert key.label == "ci"


async def test_job_persists_with_defaults(session, api_key):
    _, key_id = api_key
    job = Job(
        id=str(uuid.uuid4()),
        api_key_id=key_id,
        filename="a.pdf",
        status=JobStatus.queued,
    )
    session.add(job)
    await session.commit()
    await session.refresh(job)

    assert job.created_at is not None
    assert job.updated_at is not None
    assert job.result is None
    assert job.error is None


async def test_job_status_transition(session, api_key):
    _, key_id = api_key
    jid = str(uuid.uuid4())
    job = Job(id=jid, api_key_id=key_id, filename="a.pdf", status=JobStatus.queued)
    session.add(job)
    await session.commit()

    job.status = JobStatus.running
    await session.commit()
    job.status = JobStatus.succeeded
    job.result = {"ok": True}
    await session.commit()

    fetched = (await session.execute(select(Job).where(Job.id == jid))).scalar_one()
    assert fetched.status == JobStatus.succeeded
    assert fetched.result == {"ok": True}
