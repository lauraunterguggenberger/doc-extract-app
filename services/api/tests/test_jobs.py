import uuid

from app.middleware.auth import hash_key
from app.models import ApiKey, Job, JobStatus


async def test_returns_404_when_unknown(client, api_key):
    raw, _ = api_key
    response = await client.get(
        f"/jobs/{uuid.uuid4()}",
        headers={"X-API-Key": raw},
    )
    assert response.status_code == 404


async def test_returns_status_and_result(client, session, api_key):
    raw, key_id = api_key
    job_id = str(uuid.uuid4())
    job = Job(
        id=job_id,
        api_key_id=key_id,
        filename="x.pdf",
        status=JobStatus.succeeded,
        result={"foo": "bar", "byte_length": 5},
    )
    session.add(job)
    await session.commit()

    response = await client.get(f"/jobs/{job_id}", headers={"X-API-Key": raw})
    assert response.status_code == 200
    body = response.json()
    assert body["job_id"] == job_id
    assert body["status"] == "succeeded"
    assert body["result"] == {"foo": "bar", "byte_length": 5}
    assert body["filename"] == "x.pdf"
    assert body["error"] is None


async def test_returns_failure_with_error(client, session, api_key):
    raw, key_id = api_key
    job_id = str(uuid.uuid4())
    job = Job(
        id=job_id,
        api_key_id=key_id,
        filename="bad.pdf",
        status=JobStatus.failed,
        error="corrupt PDF header",
    )
    session.add(job)
    await session.commit()

    response = await client.get(f"/jobs/{job_id}", headers={"X-API-Key": raw})
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "failed"
    assert body["error"] == "corrupt PDF header"
    assert body["result"] is None


async def test_does_not_leak_other_tenants_jobs(client, session, api_key):
    raw, _ = api_key
    other_key = ApiKey(key_hash=hash_key("someone-else"), label="other")
    session.add(other_key)
    await session.commit()
    await session.refresh(other_key)

    job_id = str(uuid.uuid4())
    other_job = Job(
        id=job_id,
        api_key_id=other_key.id,
        filename="leak.pdf",
        status=JobStatus.succeeded,
    )
    session.add(other_job)
    await session.commit()

    response = await client.get(f"/jobs/{job_id}", headers={"X-API-Key": raw})
    assert response.status_code == 404
