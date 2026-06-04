async def test_health_returns_ok(client):
    response = await client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_health_does_not_require_auth(client):
    # No X-API-Key header — should still return 200.
    response = await client.get("/health")
    assert response.status_code == 200
