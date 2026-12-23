"""Optional password protection, for sharing the app through a public link (e.g. a Cloudflare tunnel).

Set APP_PASSWORD in Backend/.env to turn it on. Without it the app is open (fine on your own machine).

- POST /api/login with the password returns a signed token that expires after TOKEN_HOURS.
- Every other /api/ call (except health and login) needs "Authorization: Bearer <token>".
- Tokens are signed with a random key made at startup, so restarting the backend signs everyone out.
- After MAX_FAILURES wrong passwords from one address within FAILURE_WINDOW seconds, that address
  is blocked for the rest of the window.
"""

import base64
import hashlib
import hmac
import os
import secrets
import time
from collections import defaultdict, deque

TOKEN_HOURS = 12
MAX_FAILURES = 5
FAILURE_WINDOW = 15 * 60
OPEN_PATHS = {"/api/health", "/api/login"}

_signing_key = secrets.token_bytes(32)
_failures: dict[str, deque] = defaultdict(deque)


def password() -> str | None:
    return os.getenv("APP_PASSWORD") or None


def required() -> bool:
    return password() is not None


def _sign(payload: str) -> str:
    return hmac.new(_signing_key, payload.encode(), hashlib.sha256).hexdigest()


def issue_token(now: float | None = None) -> str:
    expires = int((now or time.time()) + TOKEN_HOURS * 3600)
    payload = f"{expires}.{secrets.token_hex(8)}"
    raw = f"{payload}.{_sign(payload)}"
    return base64.urlsafe_b64encode(raw.encode()).decode()


def token_valid(token: str | None, now: float | None = None) -> bool:
    if not token:
        return False
    try:
        expires, nonce, signature = base64.urlsafe_b64decode(token.encode()).decode().split(".")
        expired = int(expires) < (now or time.time())
    except (ValueError, UnicodeDecodeError):
        return False
    return hmac.compare_digest(signature, _sign(f"{expires}.{nonce}")) and not expired


def _recent_failures(client: str, now: float) -> deque:
    attempts = _failures[client]
    while attempts and attempts[0] < now - FAILURE_WINDOW:
        attempts.popleft()
    return attempts


def blocked(client: str, now: float | None = None) -> bool:
    return len(_recent_failures(client, now or time.time())) >= MAX_FAILURES


def check_password(client: str, given: str, now: float | None = None) -> bool:
    now = now or time.time()
    expected = password() or ""
    ok = bool(expected) and hmac.compare_digest(given.encode(), expected.encode())
    if not ok:
        _recent_failures(client, now).append(now)
    return ok


def client_id(headers, fallback: str | None) -> str:
    # Behind a Cloudflare tunnel every request comes from localhost; Cloudflare sets the real address.
    return headers.get("cf-connecting-ip") or fallback or "unknown"


def reset_for_tests() -> None:
    _failures.clear()
