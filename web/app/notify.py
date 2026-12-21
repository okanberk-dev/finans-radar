"""Telefona bildirim: portföy uyarılarını Web Push ile gönderir (ADR-035).

Hiçbir servisten anahtar gerekmez. VAPID anahtar çifti ilk kullanımda üretilir ve kalıcı veri
klasöründe durur. Bildirimin içeriği aboneliğin anahtarıyla şifrelenir (RFC 8291, aes128gcm);
aradaki push servisi (Apple, Google, Mozilla) yalnızca şifreli veri görür.

Dosyalar (veri klasöründe, 0600): push_vapid.json, push_subs.json, push_sent.json, push_last.json
Konteynerde:  python -m app.notify          yeni uyarıları gönderir (Coolify zamanlanmış görevi)
              python -m app.notify --test   deneme bildirimi
              python -m app.notify --dry    gönderilecek olanı yazar, göndermez
"""

from __future__ import annotations

import argparse
import base64
import fcntl
import json
import logging
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import http_ece
import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from py_vapid import Vapid02

from . import config, portfolio

log = logging.getLogger(__name__)
_lock = threading.Lock()

MAX_SUBS = 10
TTL = 24 * 3600  # telefon kapalıysa push servisi bir gün saklar
# Yalnızca tarayıcıların push servisleri (başka adrese istek atılmaz)
PUSH_HOSTS = (
    ".push.apple.com",
    ".googleapis.com",
    ".mozilla.com",
    ".mozaws.net",
    ".notify.windows.com",
)
TONES = ("neg", "warn", "pos")  # bilgi notları bildirim olmaz
MAX_BODY = 1500  # karakter; şifreli yük 4 KB sınırının altında kalır
# Ortadan kalkan uyarı bu kadar saat hatırlanır: seans içi fiyat (ADR-040) eşiğin etrafında gidip
# gelirse her geçişte yeniden bildirim gitmesin
REARM_HOURS = 12
FALLBACK_CONTACT = "https://localhost"


# ------------------------------------------------------------------ dosyalar
def _b64e(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _b64d(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _path(name: str) -> Path:
    return config.DATA_DIR / name


@contextmanager
def _locked() -> Iterator[None]:
    """Site süreci ile zamanlanmış görev aynı dosyalara yazar: süreçler arası kilit."""
    lock = _path(".push.lock")
    lock.parent.mkdir(parents=True, exist_ok=True)
    with _lock, open(lock, "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def _read(name: str, default: Any) -> Any:
    p = _path(name)
    try:
        return json.loads(p.read_text())
    except FileNotFoundError:
        return default
    except (OSError, ValueError):
        log.exception("okunamadı: %s", p)
        return default


def _write(name: str, data: Any) -> None:
    p = _path(name)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1))
    tmp.chmod(0o600)
    tmp.replace(p)


# ------------------------------------------------------------------ VAPID
def _vapid() -> Vapid02:
    with _locked():
        raw = _read("push_vapid.json", {}).get("private")
        if not raw:
            key = ec.generate_private_key(ec.SECP256R1())
            raw = _b64e(key.private_numbers().private_value.to_bytes(32, "big"))
            _write("push_vapid.json", {"private": raw, "created": _now()})
    return Vapid02.from_raw(raw.encode())


def public_key() -> str:
    """Tarayıcının abonelikte kullandığı uygulama sunucusu anahtarı (base64url)."""
    pub = _vapid().public_key.public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    return _b64e(pub)


# ------------------------------------------------------------------ abonelikler
def parse_subscription(data: Any) -> dict[str, str]:
    """Tarayıcının PushSubscription JSON'u -> saklanan kayıt. Geçersizse ValueError."""
    if not isinstance(data, dict):
        raise ValueError("Abonelik bilgisi okunamadı.")
    endpoint = str(data.get("endpoint") or "")
    u = urlparse(endpoint)
    host = (u.hostname or "").lower()
    if u.scheme != "https" or len(endpoint) > 1024 or not host.endswith(PUSH_HOSTS):
        raise ValueError("Tanınmayan bildirim servisi.")
    keys = data.get("keys")
    try:
        p256dh, auth = _b64d(str(keys["p256dh"])), _b64d(str(keys["auth"]))  # type: ignore[index]
    except (KeyError, TypeError, ValueError):
        raise ValueError("Abonelik anahtarları eksik.") from None
    if len(p256dh) != 65 or p256dh[0] != 4 or len(auth) != 16:
        raise ValueError("Abonelik anahtarları geçersiz.")
    return {"endpoint": endpoint, "p256dh": _b64e(p256dh), "auth": _b64e(auth)}


def device_label(user_agent: str) -> str:
    for needle, label in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android")):
        if needle in user_agent:
            return label
    return "Bilgisayar"


def subscriptions() -> list[dict[str, Any]]:
    subs = _read("push_subs.json", [])
    return (
        [s for s in subs if isinstance(s, dict) and s.get("endpoint")]
        if isinstance(subs, list)
        else []
    )


def add_subscription(data: Any, origin: str, device: str = "") -> dict[str, Any]:
    sub: dict[str, Any] = dict(parse_subscription(data))
    sub.update(origin=origin, device=device, added=_now())
    with _locked():
        subs = [s for s in subscriptions() if s["endpoint"] != sub["endpoint"]]
        subs.append(sub)
        _write("push_subs.json", subs[-MAX_SUBS:])
    return sub


def remove_subscription(endpoint: str) -> bool:
    with _locked():
        subs = subscriptions()
        keep = [s for s in subs if s["endpoint"] != endpoint]
        if len(keep) == len(subs):
            return False
        _write("push_subs.json", keep)
    return True


# ------------------------------------------------------------------ gönderim
def encrypt(payload: bytes, sub: dict[str, Any]) -> bytes:
    """RFC 8291: her mesaj için tek kullanımlık anahtarla aes128gcm şifreleme."""
    server_key = ec.generate_private_key(ec.SECP256R1())
    return http_ece.encrypt(
        payload,
        private_key=server_key,
        dh=_b64d(sub["p256dh"]),
        auth_secret=_b64d(sub["auth"]),
        version="aes128gcm",
    )


def _contact(sub: dict[str, Any]) -> str:
    # VAPID "sub": push servisi sorun olursa kime ulaşacağını bilsin; e-posta yerine site adresi
    origin = str(sub.get("origin") or "")
    u = urlparse(origin)
    return f"https://{u.hostname}" if u.scheme == "https" and u.hostname else FALLBACK_CONTACT


def request_for(
    sub: dict[str, Any], payload: dict[str, Any], vapid: Vapid02, urgency: str = "normal"
) -> tuple[str, bytes, dict[str, str]]:
    body = encrypt(json.dumps(payload, ensure_ascii=False).encode(), sub)
    u = urlparse(sub["endpoint"])
    claims = {
        "aud": f"{u.scheme}://{u.netloc}",
        "sub": _contact(sub),
        "exp": int(time.time()) + 12 * 3600,
    }
    headers = {
        "TTL": str(TTL),
        "Content-Encoding": "aes128gcm",
        "Content-Type": "application/octet-stream",
        "Urgency": urgency,
        **vapid.sign(claims),
    }
    return sub["endpoint"], body, headers


def send(payload: dict[str, Any], subs: list[dict[str, Any]] | None = None) -> dict[str, int]:
    """Tüm abonelere gönderir; servis 404/410 derse (abonelik bitmiş) kaydı siler."""
    subs = subscriptions() if subs is None else subs
    result = {"sent": 0, "failed": 0, "removed": 0}
    if not subs:
        return result
    vapid = _vapid()
    gone: list[str] = []
    with httpx.Client(timeout=15) as client:
        for s in subs:
            host = urlparse(s["endpoint"]).hostname
            try:
                url, body, headers = request_for(s, payload, vapid)
                code = client.post(url, content=body, headers=headers).status_code
            except (httpx.HTTPError, ValueError):
                log.warning("bildirim gönderilemedi: %s", host, exc_info=True)
                result["failed"] += 1
                continue
            if code in (200, 201, 202):
                result["sent"] += 1
            elif code in (404, 410):
                gone.append(s["endpoint"])
            else:
                # Uç adresi bir yetki bilgisidir: günlüğe yalnızca sunucu adı yazılır
                log.warning("bildirim reddedildi: %s HTTP %s", host, code)
                result["failed"] += 1
    for endpoint in gone:
        if remove_subscription(endpoint):
            result["removed"] += 1
    return result


# ------------------------------------------------------------------ uyarılar
def alert_key(a: dict[str, Any]) -> str:
    """Aynı durum her gün yeniden bildirilmesin: sayılar değil kural, sembol, yön ve olay günü."""
    return "|".join(str(a.get(k) or "") for k in ("rule", "symbol", "tone", "event"))


def compose(new: list[dict[str, Any]]) -> dict[str, str]:
    if len(new) == 1:
        title, body = new[0]["title"], new[0]["text"]
    else:
        title = f"{len(new)} yeni portföy uyarısı"
        body = "\n".join(f"• {a['title']}" for a in new)
    if len(body) > MAX_BODY:
        body = body[: MAX_BODY - 1] + "…"
    return {"title": title, "body": body, "url": "/portfoy"}


def active_alerts(today: date | None = None) -> list[dict[str, Any]]:
    return [a for a in portfolio.view(today=today)["alerts"] if a["tone"] in TONES]


def run(today: date | None = None, dry: bool = False) -> dict[str, Any]:
    """Yeni uyarıları bir bildirimde toplar. Hiçbir cihaza gitmezse gönderilmiş sayılmaz."""
    active = active_alerts(today)
    keys = {alert_key(a): a for a in active}
    with _locked():
        sent_before = _read("push_sent.json", {})
    if not isinstance(sent_before, dict):
        sent_before = {}
    new = [a for k, a in keys.items() if k not in sent_before]
    subs = subscriptions()
    out: dict[str, Any] = {"active": len(active), "new": len(new), "devices": len(subs)}
    if dry:
        out["preview"] = compose(new) if new else None
        return out
    stamp = _now()
    if new:
        if not subs:
            return out  # abone olunca mevcut uyarılar ilk kontrolde gelsin
        res = send(compose(new), subs)
        out.update(res)
        if res["sent"] == 0:
            return out
    # Etkin uyarıların zamanı yenilenir; ortadan kalkan uyarı REARM_HOURS sonra unutulur ve aynı
    # durum ondan sonra yeniden oluşursa tekrar bildirilir
    state = {k: stamp for k in keys}
    now = datetime.fromisoformat(stamp)
    for k, seen in sent_before.items():
        if k in state:
            continue
        try:
            age = now - datetime.fromisoformat(str(seen))
        except ValueError:
            continue
        if age < timedelta(hours=REARM_HOURS):
            state[k] = seen
    with _locked():
        _write("push_sent.json", state)
        last = _read("push_last.json", {})
        last = last if isinstance(last, dict) else {}
        last.update(at=stamp, active=len(active), new=len(new))
        if out.get("sent"):
            last["sent_at"] = stamp
        _write("push_last.json", last)
    return out


def test_payload() -> dict[str, str]:
    try:
        n = len(active_alerts())
    except Exception:  # veri yoksa da deneme çalışsın
        log.exception("uyarılar okunamadı")
        n = 0
    body = "Bildirimler bu cihazda açık."
    body += (
        f" Portföyünde şu an {n} uyarı var; ayrıntıları bir sonraki kontrolde gelir."
        if n
        else " Yeni bir uyarı oluşunca buraya gelecek."
    )
    return {"title": "Finans Radarı", "body": body, "url": "/portfoy", "tag": "deneme"}


def status() -> dict[str, Any]:
    subs = subscriptions()
    last = _read("push_last.json", {})
    last = last if isinstance(last, dict) else {}
    return {
        "devices": [{"device": s.get("device") or "Cihaz", "added": s.get("added")} for s in subs],
        "last_run": last.get("at"),
        "last_sent": last.get("sent_at"),
    }


def main() -> None:
    logging.basicConfig(level=logging.WARNING)
    ap = argparse.ArgumentParser(description="Portföy uyarılarını telefona gönderir")
    ap.add_argument("--test", action="store_true", help="deneme bildirimi gönder")
    ap.add_argument("--dry", action="store_true", help="gönderme, yalnızca yaz")
    args = ap.parse_args()
    if args.test:
        print(send(test_payload()))
        return
    out = run(dry=args.dry)
    preview = out.pop("preview", None)
    print(out)
    if preview:
        print(preview["title"])
        print(preview["body"])


if __name__ == "__main__":
    main()
