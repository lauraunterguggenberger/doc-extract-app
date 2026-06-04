from app.middleware.auth import hash_key


def test_hash_key_is_deterministic():
    assert hash_key("abc") == hash_key("abc")


def test_hash_key_differs_per_input():
    assert hash_key("abc") != hash_key("abd")


def test_hash_key_returns_sha256_hex():
    h = hash_key("anything")
    assert isinstance(h, str)
    assert len(h) == 64
    int(h, 16)  # is hex


async def test_extract_rejects_missing_key(client):
    response = await client.post("/extract", files={"file": ("test.pdf", b"data")})
    assert response.status_code == 401


async def test_extract_rejects_invalid_key(client):
    response = await client.post(
        "/extract",
        headers={"X-API-Key": "not-a-real-key"},
        files={"file": ("test.pdf", b"data")},
    )
    assert response.status_code == 401
    assert "invalid" in response.json()["detail"].lower()


async def test_extract_accepts_valid_key(client, api_key):
    raw, _ = api_key
    response = await client.post(
        "/extract",
        headers={"X-API-Key": raw},
        files={"file": ("test.pdf", b"data")},
    )
    assert response.status_code == 200


async def test_jobs_rejects_missing_key(client):
    response = await client.get("/jobs/00000000-0000-0000-0000-000000000000")
    assert response.status_code == 401
