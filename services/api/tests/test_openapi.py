from fastapi.testclient import TestClient

from app.main import app


def test_openapi_schema() -> None:
    client = TestClient(app)
    response = client.get("/openapi.json")
    assert response.status_code == 200
    body = response.json()
    assert body["info"]["title"] == "doc-extract API"
    assert "/health" in body["paths"]
    assert "/extract" in body["paths"]
    assert "/jobs/{job_id}" in body["paths"]
    schemes = body["components"]["securitySchemes"]
    assert any(
        s.get("type") == "apiKey" and s.get("name") == "X-API-Key" and s.get("in") == "header"
        for s in schemes.values()
    )


def test_docs_ui_available() -> None:
    client = TestClient(app)
    assert client.get("/docs").status_code == 200
