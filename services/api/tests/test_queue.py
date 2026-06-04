import base64
import json

from app.queue import enqueue_job


async def test_enqueue_pushes_payload(fake_redis, monkeypatch):
    monkeypatch.setattr("app.queue._redis", fake_redis)
    await enqueue_job("job-1", b"hello", "doc.pdf")

    items = await fake_redis.lrange("test:jobs", 0, -1)
    assert len(items) == 1
    msg = json.loads(items[0])
    assert msg["job_id"] == "job-1"
    assert msg["filename"] == "doc.pdf"
    assert base64.b64decode(msg["payload_b64"]) == b"hello"


async def test_enqueue_preserves_order(fake_redis, monkeypatch):
    monkeypatch.setattr("app.queue._redis", fake_redis)
    await enqueue_job("a", b"1", "a.pdf")
    await enqueue_job("b", b"2", "b.pdf")
    await enqueue_job("c", b"3", "c.pdf")

    items = await fake_redis.lrange("test:jobs", 0, -1)
    ids = [json.loads(i)["job_id"] for i in items]
    assert ids == ["a", "b", "c"]


async def test_enqueue_handles_empty_payload(fake_redis, monkeypatch):
    monkeypatch.setattr("app.queue._redis", fake_redis)
    await enqueue_job("empty", b"", "empty.pdf")

    items = await fake_redis.lrange("test:jobs", 0, -1)
    msg = json.loads(items[0])
    assert base64.b64decode(msg["payload_b64"]) == b""


async def test_enqueue_handles_large_payload(fake_redis, monkeypatch):
    monkeypatch.setattr("app.queue._redis", fake_redis)
    big = b"\x00" * (256 * 1024)
    await enqueue_job("big", big, "big.pdf")

    items = await fake_redis.lrange("test:jobs", 0, -1)
    msg = json.loads(items[0])
    assert base64.b64decode(msg["payload_b64"]) == big
