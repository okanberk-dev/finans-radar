"""Form ile giriş: imzalı oturum çerezi ve deneme sınırı.

Çerez = base64(json{u, exp}) + "." + HMAC-SHA256. Anahtar, kalıcı rastgele sır ile site
parolasının özetinden türetilir: parola değişince tüm oturumlar düşer.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
from collections import deque

from . import config

COOKIE = "fr_oturum"
SESSION_DAYS = 30
MAX_ATTEMPTS = 8  # pencere başına IP başına hatalı deneme
WINDOW_S = 15 * 60

_attempts: dict[str, deque[float]] = {}
_lock = threading.Lock()


def _secret() -> bytes:
    env = config.SESSION_SECRET
    if env:
        base = env.encode()
    else:
        path = config.DATA_DIR / ".session_secret"
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(secrets.token_hex(32))
            path.chmod(0o600)
        base = path.read_text().strip().encode()
    pw = hashlib.sha256(config.SITE_PASSWORD.encode()).digest()
    return hashlib.sha256(base + pw).digest()


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def make_token(user: str) -> str:
    payload = _b64(json.dumps({"u": user, "exp": int(time.time()) + SESSION_DAYS * 86400}).encode())
    sig = _b64(hmac.new(_secret(), payload.encode(), hashlib.sha256).digest())
    return f"{payload}.{sig}"


def read_token(token: str | None) -> str | None:
    """Geçerli oturumun kullanıcısı; yoksa None."""
    if not token or "." not in token or not config.SITE_PASSWORD:
        return None
    payload, sig = token.rsplit(".", 1)
    expected = _b64(hmac.new(_secret(), payload.encode(), hashlib.sha256).digest())
    if not hmac.compare_digest(sig, expected):
        return None
    try:
        data = json.loads(_unb64(payload))
    except ValueError:
        return None
    if data.get("exp", 0) < time.time():
        return None
    if data.get("u", "").lower() != config.SITE_USER.lower():
        return None
    return data["u"]


def check_credentials(user: str, password: str) -> bool:
    if not config.SITE_PASSWORD:
        return False
    ok_user = hmac.compare_digest(user.strip().lower().encode(), config.SITE_USER.lower().encode())
    ok_pwd = hmac.compare_digest(password.encode(), config.SITE_PASSWORD.encode())
    return ok_user and ok_pwd


def too_many_attempts(ip: str) -> bool:
    now = time.monotonic()
    with _lock:
        q = _attempts.setdefault(ip, deque())
        while q and now - q[0] > WINDOW_S:
            q.popleft()
        return len(q) >= MAX_ATTEMPTS


def record_failure(ip: str) -> None:
    with _lock:
        _attempts.setdefault(ip, deque()).append(time.monotonic())


def clear_failures(ip: str) -> None:
    with _lock:
        _attempts.pop(ip, None)
