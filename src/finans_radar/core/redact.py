"""Hata mesajlarından anahtarları temizler (URL sorgu parametreleri, başlıklar)."""

from __future__ import annotations

import re

_PATTERNS = [
    re.compile(r"(api_token|apiKey|apikey|api_key|key|token)=([^&\s'\"]+)", re.IGNORECASE),
    re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]+", re.IGNORECASE),
]


def redact(text: str) -> str:
    text = _PATTERNS[0].sub(r"\1=***", text)
    return _PATTERNS[1].sub(r"\1***", text)


def safe_error(exc: BaseException, limit: int = 300) -> str:
    return redact(f"{type(exc).__name__}: {exc}")[:limit]
