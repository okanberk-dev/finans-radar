"""Kibar HTTP istemcisi: alan adı başına hız sınırı, yeniden deneme, açıklayıcı User-Agent."""

from __future__ import annotations

import logging
import threading
import time
from typing import Any
from urllib.parse import urlparse

import httpx
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from finans_radar.core.redact import redact

log = logging.getLogger(__name__)


class _RedactFilter(logging.Filter):
    """httpx her isteği tam URL'siyle loglar; sorguda anahtar giden API'lerde (FRED, EODHD)
    `api_key=...` log satırına sızmasın."""

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        clean = redact(msg)
        if clean != msg:
            record.msg, record.args = clean, None
        return True


logging.getLogger("httpx").addFilter(_RedactFilter())

# Alan adı başına iki istek arasındaki en az süre (saniye)
DEFAULT_MIN_INTERVAL = 0.5
HOST_MIN_INTERVAL: dict[str, float] = {
    "www.tcmb.gov.tr": 0.5,
    "evds3.tcmb.gov.tr": 0.5,
    # KAP 5 dakikada ~100 istekten sonra bağlantıyı 5 dakika kapatıyor (21.12.2026 günlüğü);
    # 3 sn tam o sınırdaydı. 5 sn = 5 dakikada en çok 60 istek (ADR-043 Değişiklik 1)
    "www.kap.org.tr": 5.0,
    "kap.org.tr": 5.0,
    "data.sec.gov": 0.15,  # SEC sınırı saniyede 10 istek
    "www.sec.gov": 0.15,
    "fred.stlouisfed.org": 0.5,
    "api.stlouisfed.org": 0.6,  # FRED API: dakikada 120 istek
    "api.massive.com": 12.5,  # Ücretsiz plan: dakikada 5 istek
    "api.polygon.io": 12.5,
    # Ücretsiz plan saatte 50 istek; anahtar sitenin anlık fiyat göreviyle paylaşılır: geçmiş işi
    # saatte en fazla 40 istek atar, 10'u siteye kalır (ADR-041)
    "api.tiingo.com": 90.0,
    "www.tsb.org.tr": 2.0,
    "en.wikipedia.org": 1.0,
    "eodhd.com": 0.2,
}


_TR_ASCII = str.maketrans("şŞğĞıİçÇöÖüÜ", "sSgGiIcCoOuU")


def ascii_header(value: str | None) -> str:
    """HTTP başlık değeri ASCII olmalı (httpx başka karakterde UnicodeEncodeError verir).

    Türkçe harfler karşılıklarına çevrilir ("Şahin" -> "Sahin"), kalan aksanlar ayrıştırılıp
    atılır, satır sonu ve fazla boşluk tek boşluğa iner. SEC_USER_AGENT gibi elle girilen
    değerler için."""
    import unicodedata

    text = unicodedata.normalize("NFKD", str(value or "").translate(_TR_ASCII))
    text = text.encode("ascii", "ignore").decode("ascii")
    return " ".join(text.split())


class RetryableHTTPError(Exception):
    """429 ve 5xx gibi tekrar denenebilir yanıtlar."""


class HttpClient:
    def __init__(
        self,
        user_agent: str,
        timeout: float = 60.0,
        min_interval: dict[str, float] | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._client = httpx.Client(
            headers={"User-Agent": ascii_header(user_agent), "Accept-Encoding": "gzip, deflate"},
            timeout=timeout,
            follow_redirects=True,
            transport=transport,
        )
        self._min_interval = {**HOST_MIN_INTERVAL, **(min_interval or {})}
        self._last_call: dict[str, float] = {}
        self._lock = threading.Lock()

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> HttpClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _throttle(self, url: str) -> None:
        host = urlparse(url).netloc
        interval = self._min_interval.get(host, DEFAULT_MIN_INTERVAL)
        with self._lock:
            wait = self._last_call.get(host, 0.0) + interval - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._last_call[host] = time.monotonic()

    @retry(
        retry=retry_if_exception_type((RetryableHTTPError, httpx.TransportError)),
        wait=wait_exponential(multiplier=2, min=2, max=60),
        stop=stop_after_attempt(5),
        reraise=True,
    )
    def request(self, method: str, url: str, **kwargs: Any) -> httpx.Response:
        self._throttle(url)
        response = self._client.request(method, url, **kwargs)
        if response.status_code == 429 or response.status_code >= 500:
            raise RetryableHTTPError(f"{response.status_code} {url}")
        return response

    def get(self, url: str, *, allow_404: bool = False, **kwargs: Any) -> httpx.Response | None:
        """GET isteği. allow_404=True ise 404'te None döner (ör. tatil günü dosyası yok)."""
        response = self.request("GET", url, **kwargs)
        if allow_404 and response.status_code == 404:
            return None
        response.raise_for_status()
        return response

    def post(self, url: str, **kwargs: Any) -> httpx.Response:
        response = self.request("POST", url, **kwargs)
        response.raise_for_status()
        return response
