import base64
import time

import pytest

from app import auth

PASSWORD = "correct horse battery"


@pytest.fixture
def protected(monkeypatch):
    monkeypatch.setenv("APP_PASSWORD", PASSWORD)
    monkeypatch.setenv("AI_PROVIDER", "demo")


def login(client, password, ip=None):
    headers = {"cf-connecting-ip": ip} if ip else {}
    return client.post("/api/login", json={"password": password}, headers=headers)


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_sign_in_required_reply_carries_cors_header(client, protected):
    # A deployed frontend on another address must be able to read the 401, or the browser
    # reports a CORS error and the sign-in form never appears.
    origin = "http://localhost:5173"
    r = client.get("/api/ai/status", headers={"Origin": origin})
    assert r.status_code == 401 and r.headers.get("access-control-allow-origin") == origin


def test_open_when_no_password_is_set(client):
    assert client.get("/api/health").json()["sign_in_required"] is False
    assert client.get("/api/ai/status").status_code == 200


def test_every_api_call_needs_sign_in(client, protected):
    assert client.get("/api/health").json()["sign_in_required"] is True  # health stays open
    for method, path in [("get", "/api/ai/status"), ("post", "/api/excel/read"), ("post", "/api/ai/analyze"),
                         ("post", "/api/excel/export")]:
        r = getattr(client, method)(path)
        assert r.status_code == 401 and r.json()["detail"] == "Please sign in.", path


def test_login_and_use_the_token(client, protected):
    r = login(client, PASSWORD)
    assert r.status_code == 200 and r.json()["expires_in_hours"] == auth.TOKEN_HOURS
    token = r.json()["token"]
    assert client.get("/api/ai/status", headers=bearer(token)).json()["mode"] == "demo"


def test_wrong_password(client, protected):
    r = login(client, "guess")
    assert r.status_code == 401 and r.json()["detail"] == "Wrong password."


@pytest.mark.parametrize("token", ["", "garbage", base64.urlsafe_b64encode(b"9999999999.abc.fake").decode()])
def test_bad_tokens_are_rejected(client, protected, token):
    assert client.get("/api/ai/status", headers=bearer(token)).status_code == 401


def test_tampered_token_is_rejected(client, protected):
    expires, nonce, sig = base64.urlsafe_b64decode(login(client, PASSWORD).json()["token"]).decode().split(".")
    forged = base64.urlsafe_b64encode(f"{int(expires) + 999999}.{nonce}.{sig}".encode()).decode()
    assert client.get("/api/ai/status", headers=bearer(forged)).status_code == 401


def test_tokens_expire():
    token = auth.issue_token(now=time.time() - (auth.TOKEN_HOURS * 3600 + 10))
    assert not auth.token_valid(token)
    assert auth.token_valid(auth.issue_token())


def test_repeated_wrong_passwords_block_that_address_only(client, protected):
    for _ in range(auth.MAX_FAILURES):
        assert login(client, "wrong", ip="203.0.113.9").status_code == 401
    r = login(client, PASSWORD, ip="203.0.113.9")  # even the right password is refused while blocked
    assert r.status_code == 429 and "15 minutes" in r.json()["detail"]
    assert login(client, PASSWORD, ip="198.51.100.4").status_code == 200  # other people are not affected


def test_block_ends_after_the_window():
    now = time.time()
    for _ in range(auth.MAX_FAILURES):
        auth.check_password("x", "wrong", now=now)
    assert auth.blocked("x", now=now)
    assert not auth.blocked("x", now=now + auth.FAILURE_WINDOW + 1)
