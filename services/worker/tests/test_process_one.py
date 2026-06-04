import base64
import json

from worker import main as worker_main


async def test_consumes_job_and_marks_succeeded(fake_redis, monkeypatch):
    update_calls: list[tuple[str, dict]] = []

    async def fake_update(job_id, **kwargs):
        update_calls.append((job_id, kwargs))

    async def fast_extract(payload, filename):
        return {"filename": filename, "byte_length": len(payload), "fields": {}}

    monkeypatch.setattr(worker_main, "update_job", fake_update)
    monkeypatch.setattr(worker_main, "extract", fast_extract)

    msg = json.dumps(
        {
            "job_id": "abc",
            "filename": "test.pdf",
            "payload_b64": base64.b64encode(b"hello").decode(),
        }
    )
    await fake_redis.rpush("test:jobs", msg)

    await worker_main.process_one(fake_redis)

    statuses = [c[1]["status"] for c in update_calls]
    assert "running" in statuses
    assert statuses[-1] == "succeeded"

    final_id, final_kwargs = update_calls[-1]
    assert final_id == "abc"
    assert final_kwargs["result"]["filename"] == "test.pdf"
    assert final_kwargs["result"]["byte_length"] == 5


async def test_marks_failed_when_extract_raises(fake_redis, monkeypatch):
    update_calls: list[tuple[str, dict]] = []

    async def fake_update(job_id, **kwargs):
        update_calls.append((job_id, kwargs))

    async def boom(payload, filename):
        raise ValueError("oops")

    monkeypatch.setattr(worker_main, "update_job", fake_update)
    monkeypatch.setattr(worker_main, "extract", boom)

    msg = json.dumps(
        {
            "job_id": "fail-job",
            "filename": "f.pdf",
            "payload_b64": base64.b64encode(b"x").decode(),
        }
    )
    await fake_redis.rpush("test:jobs", msg)

    await worker_main.process_one(fake_redis)

    final_id, final_kwargs = update_calls[-1]
    assert final_id == "fail-job"
    assert final_kwargs["status"] == "failed"
    assert "oops" in final_kwargs["error"]


async def test_pops_from_queue(fake_redis, monkeypatch):
    async def noop_update(job_id, **kwargs):
        pass

    async def noop_extract(payload, filename):
        return {"filename": filename, "byte_length": len(payload), "fields": {}}

    monkeypatch.setattr(worker_main, "update_job", noop_update)
    monkeypatch.setattr(worker_main, "extract", noop_extract)

    msg = json.dumps(
        {"job_id": "j1", "filename": "a.pdf", "payload_b64": base64.b64encode(b"a").decode()}
    )
    await fake_redis.rpush("test:jobs", msg)

    assert await fake_redis.llen("test:jobs") == 1
    await worker_main.process_one(fake_redis)
    assert await fake_redis.llen("test:jobs") == 0


async def test_processes_multiple_jobs_in_order(fake_redis, monkeypatch):
    handled: list[str] = []

    async def fake_update(job_id, **kwargs):
        if kwargs.get("status") == "succeeded":
            handled.append(job_id)

    async def fast_extract(payload, filename):
        return {"filename": filename, "byte_length": len(payload), "fields": {}}

    monkeypatch.setattr(worker_main, "update_job", fake_update)
    monkeypatch.setattr(worker_main, "extract", fast_extract)

    for jid in ["j1", "j2", "j3"]:
        msg = json.dumps(
            {"job_id": jid, "filename": f"{jid}.pdf", "payload_b64": base64.b64encode(b"x").decode()}
        )
        await fake_redis.rpush("test:jobs", msg)

    for _ in range(3):
        await worker_main.process_one(fake_redis)

    assert handled == ["j1", "j2", "j3"]
