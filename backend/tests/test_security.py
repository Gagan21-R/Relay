"""HTTP hardening: security headers, input limits, the intake rate limit and the optional officer token."""
import pytest

from app.core.config import get_settings
from app.core.privacy import hash_phone, mask_phone
from app.core.security import RateLimiter
from app.main import intake_limiter


def test_security_headers_on_api_responses(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    for header in ("X-Content-Type-Options", "X-Frame-Options", "Referrer-Policy", "Content-Security-Policy"):
        assert header in r.headers
    assert r.headers["X-Frame-Options"] == "DENY"
    assert "default-src 'none'" in r.headers["Content-Security-Policy"]


def test_hsts_only_over_https(client):
    assert "Strict-Transport-Security" not in client.get("/api/health").headers
    assert "Strict-Transport-Security" in client.get("/api/health", headers={"X-Forwarded-Proto": "https"}).headers


def test_cors_allows_only_known_headers(client):
    origin = get_settings().cors_list[0]
    ok = client.options("/api/health", headers={"Origin": origin, "Access-Control-Request-Method": "GET",
                                                "Access-Control-Request-Headers": "X-Role"})
    assert ok.status_code == 200
    bad = client.options("/api/health", headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "GET"})
    assert bad.headers.get("access-control-allow-origin") is None


@pytest.mark.parametrize("body", [
    {"text": "x"},                                   # too short
    {"text": "a" * 2001},                            # too long
    {"text": "flood here", "lat": 123.0},            # impossible latitude
    {"text": "flood here", "name": "n" * 500},       # oversized name
])
def test_web_intake_rejects_bad_input(client, body):
    assert client.post("/api/intake/web", json=body).status_code == 422


def test_oversized_body_is_refused(client):
    r = client.post("/api/intake/web", content=b"{}", headers={"Content-Type": "application/json",
                                                               "Content-Length": str(50 * 1024 * 1024)})
    assert r.status_code == 413


def test_rate_limiter_window():
    rl = RateLimiter(limit=2, window_s=60)
    assert rl.allow("a", "intake", now=0)[0]
    assert rl.allow("a", "intake", now=1)[0]
    ok, retry = rl.allow("a", "intake", now=2)
    assert not ok and retry > 0
    assert rl.allow("b", "intake", now=2)[0]          # other clients are not affected
    assert rl.allow("a", "intake", now=61)[0]         # the window slides
    assert RateLimiter(limit=0).allow("a", "intake")[0]


def test_intake_is_rate_limited_per_client(client):
    old = intake_limiter.limit
    intake_limiter.reset()
    intake_limiter.limit = 2
    try:
        hdr = {"X-Forwarded-For": "203.0.113.9"}
        codes = [client.post("/api/intake/web", json={"text": "x"}, headers=hdr).status_code for _ in range(3)]
        assert codes[:2] == [422, 422] and codes[2] == 429
        # read-only routes and other clients are untouched
        assert client.get("/api/health", headers=hdr).status_code == 200
        assert client.post("/api/intake/web", json={"text": "x"}, headers={"X-Forwarded-For": "198.51.100.1"}).status_code == 422
    finally:
        intake_limiter.limit = old
        intake_limiter.reset()


def test_officer_token_when_configured(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "officer_token", "s3cret")
    r = client.post("/api/plans/999999/approve", json={}, headers={"X-Role": "duty_officer"})
    assert r.status_code == 401
    r = client.post("/api/plans/999999/approve", json={}, headers={"X-Role": "duty_officer", "X-Officer-Token": "s3cret"})
    assert r.status_code != 401
    # volunteers and viewers do not need it (they cannot approve anyway)
    assert client.post("/api/plans/999999/approve", json={}, headers={"X-Role": "viewer"}).status_code in (403, 404)


def test_unknown_role_is_refused(client):
    assert client.post("/api/plans/1/approve", json={}, headers={"X-Role": "admin"}).status_code == 403


def test_phone_numbers_are_hashed_and_masked():
    h = hash_phone("9876543210")
    assert h == hash_phone("+91 98765 43210") and len(h) == 64 and "9876543210" not in h
    masked = mask_phone("+919876543210")
    assert masked.startswith("+91") and "X" in masked and "98765" not in masked
