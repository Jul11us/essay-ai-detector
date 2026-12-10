"""Other websites must not be able to drive the local API through the user's browser."""

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.origin_guard import origin_allowed

# A pure-validation endpoint: it answers without models, so any status but 403 means "let through".
URL = "/api/evaluation/manifest"


@pytest.mark.parametrize(
    "origin",
    [
        "https://evil.example",
        "http://evil.example:8000",  # DNS rebinding: a foreign name resolved to 127.0.0.1
        "http://127.0.0.1.evil.example",
        "null",  # sandboxed iframes and file:// pages
        "http://localhost:notaport",
        "ftp://127.0.0.1",
    ],
)
def test_cross_site_writes_are_rejected_before_reaching_the_app(origin):
    response = TestClient(app).post(URL, json={}, headers={"Origin": origin})
    assert response.status_code == 403
    assert response.json()["error"] == "forbidden_origin"


def test_rejection_happens_before_the_body_is_read():
    # Over the upload cap: the body limit would answer 400; the origin guard is outside it.
    response = TestClient(app).post(
        URL,
        content=b"x" * 64,
        headers={"Origin": "https://evil.example", "Content-Length": str(10**9)},
    )
    assert response.status_code == 403


@pytest.mark.parametrize(
    "origin",
    [
        "http://127.0.0.1:5173",  # Vite dev server
        "http://localhost:5173",
        "http://127.0.0.1:8000",  # the backend serving the built frontend (Docker, 打开.bat)
        "http://localhost:8000",
        "http://[::1]:8000",
    ],
)
def test_pages_served_from_this_machine_are_allowed(origin):
    response = TestClient(app).post(URL, json={}, headers={"Origin": origin})
    assert response.status_code != 403


def test_requests_without_origin_are_not_browsers_and_pass():
    assert TestClient(app).post(URL, json={}).status_code != 403


def test_reads_are_not_blocked():
    response = TestClient(app).get("/api/health", headers={"Origin": "https://evil.example"})
    assert response.status_code == 200


def test_extra_origins_are_exact_matches():
    extra = frozenset({"https://school.example"})
    assert origin_allowed("https://school.example", extra)
    assert origin_allowed("https://school.example/", extra)
    assert not origin_allowed("https://school.example.evil", extra)
    assert not origin_allowed("http://school.example", extra)


def test_extra_origins_come_from_the_environment(monkeypatch):
    from app.origin_guard import OriginGuardMiddleware

    monkeypatch.setenv("DETECTOR_ALLOWED_ORIGINS", "https://school.example/, http://lab.local:9000")
    guard = OriginGuardMiddleware(app=None)
    assert guard.extra == {"https://school.example", "http://lab.local:9000"}
