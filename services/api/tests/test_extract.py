import base64
import json

from sqlalchemy import select

from app.models import Job, JobStatus


async def test_creates_job_row(client, session, api_key):
    raw, _ = api_key
    response = await client.post(
        "/extract",
        headers={"X-API-Key": raw},
        files={"file": ("invoice.pdf", b"%PDF-1.4 fake bytes")},
    )
    assert response.status_code == 200
    body = response.json()
    assert "job_id" in body
    assert body["status"] == "queued"

    job = (await session.execute(select(Job).where(Job.id == body["job_id"]))).scalar_one()
    assert job.filename == "invoice.pdf"
    assert job.status == JobStatus.queued


async def test_job_belongs_to_calling_api_key(client, session, api_key):
    raw, key_id = api_key
    response = await client.post(
        "/extract",
        headers={"X-API-Key": raw},
        files={"file": ("a.pdf", b"x")},
    )
    job = (
        await session.execute(select(Job).where(Job.id == response.json()["job_id"]))
    ).scalar_one()
    assert job.api_key_id == key_id


async def test_enqueues_payload_to_redis(client, fake_redis, api_key):
    raw, _ = api_key
    response = await client.post(
        "/extract",
        headers={"X-API-Key": raw},
        files={"file": ("doc.pdf", b"hello-bytes")},
    )
    assert response.status_code == 200

    items = await fake_redis.lrange("test:jobs", 0, -1)
    assert len(items) == 1
    msg = json.loads(items[0])
    assert msg["job_id"] == response.json()["job_id"]
    assert msg["filename"] == "doc.pdf"
    assert base64.b64decode(msg["payload_b64"]) == b"hello-bytes"


async def test_unique_job_ids_per_request(client, api_key):
    raw, _ = api_key
    ids = []
    for _ in range(3):
        r = await client.post(
            "/extract",
            headers={"X-API-Key": raw},
            files={"file": ("test.pdf", b"x")},
        )
        ids.append(r.json()["job_id"])
    assert len(set(ids)) == 3


async def test_filename_preserved(client, session, api_key):
    raw, _ = api_key
    response = await client.post(
        "/extract",
        headers={"X-API-Key": raw},
        files={"file": ("invoice 2026-Q1.pdf", b"x")},
    )
    job = (
        await session.execute(select(Job).where(Job.id == response.json()["job_id"]))
    ).scalar_one()
    assert job.filename == "invoice 2026-Q1.pdf"
