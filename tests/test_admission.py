from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import HTTPException, Request

from app import abuse


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("GUARD_DIR", str(tmp_path))
    monkeypatch.setenv("GUARD_CODE_SECRET", "test-" * 8)
    monkeypatch.setenv("GUARD_ENABLE", "1")
    monkeypatch.delenv("GUARD_TRUSTED_PROXIES", raising=False)


def request(code="", ip="192.0.2.1"):
    return Request(
        {
            "type": "http",
            "client": (ip, 45),
            "headers": [(b"x-email-code", code.encode()), (b"x-forwarded-for", b"198.51.100.1")],
        }
    )


def test_trust_explicit_proxy_only(monkeypatch):
    assert abuse.client_ip(request().scope) == "192.0.2.1"
    monkeypatch.setenv("GUARD_TRUSTED_PROXIES", "192.0.2.1/32")
    assert abuse.client_ip(request().scope) == "198.51.100.1"


def test_codes_expire_are_single_use_and_bound(monkeypatch):
    sent = {}
    monkeypatch.setattr(abuse, "send_email", lambda email, code: sent.update({email: code}))
    email = "person@example.org"
    with pytest.raises(HTTPException) as e:
        abuse.signup(request(), email)
    assert e.value.status_code == 428
    abuse.issue("ip", email)
    code = sent[email]
    with pytest.raises(HTTPException):
        abuse.signup(request(code), "another@example.org")
    abuse.signup(request(code), email)
    with pytest.raises(HTTPException):
        abuse.signup(request(code), email)
    abuse.issue("ip", "next@example.org")
    now = abuse.time.time()
    monkeypatch.setattr(abuse.time, "time", lambda: now + 301)
    with pytest.raises(HTTPException):
        abuse.validate_code("next@example.org", sent["next@example.org"])


def test_parallel_limit():
    def check(_):
        try:
            abuse.limit(("one", 3600, 3))
            return True
        except HTTPException as e:
            assert e.status_code == 429
            return False

    with ThreadPoolExecutor(max_workers=8) as pool:
        assert sum(pool.map(check, range(16))) == 3


@pytest.mark.asyncio
async def test_login_requires_verification_after_five_failures():
    for _ in range(5):
        await abuse.login(request(), "person")
    with pytest.raises(HTTPException) as e:
        await abuse.login(request(), "person")
    assert e.value.status_code == 428


@pytest.mark.asyncio
async def test_upload_checks_size_before_processing():
    result = []

    async def send(message):
        result.append(message)

    scope = {
        "type": "http",
        "method": "POST",
        "path": "/upload",
        "headers": [(b"content-length", b"999999999")],
    }
    await abuse.Ingress(None)(scope, None, send)
    assert result[0]["status"] == 413


@pytest.mark.asyncio
async def test_concurrent_upload_limit_and_release_on_failure():
    async def interrupted(*args):
        raise RuntimeError("client disconnected")

    sent = []

    async def send(message):
        sent.append(message)

    app = abuse.Ingress(interrupted)
    scope = {"type": "http", "method": "POST", "path": "/import/guide", "headers": []}
    with app.uploads, app.uploads, app.uploads:
        await app(scope, None, send)
        assert sent[0]["status"] == 429
    with app.uploads, app.uploads:
        for _ in range(2):
            with pytest.raises(RuntimeError, match="disconnected"):
                await app(scope, None, send)
