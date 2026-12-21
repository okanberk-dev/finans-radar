"""Telefona bildirim (Web Push): abonelik, şifreleme, tekrar eleme ve uçlar (ağa çıkmadan)."""

from __future__ import annotations

import base64
import itertools
import json
from datetime import date

import http_ece
import httpx
import pytest
import respx
import webdata
from app import config, notify, portfolio
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from py_vapid import Vapid02

FILES = ("push_vapid.json", "push_subs.json", "push_sent.json", "push_last.json")


@pytest.fixture
def push_dir(site, monkeypatch):
    monkeypatch.setattr(config, "PORTFOLIO_SEED", "")

    def clean():
        for name in (*FILES, portfolio.FILE):
            (site / name).unlink(missing_ok=True)

    clean()
    yield site
    clean()


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _browser_sub(host: str = "fcm.googleapis.com", path: str = "abc123"):
    """Tarayıcının üreteceği gibi bir abonelik; özel anahtar testte kalır (şifre çözmek için)."""
    key = ec.generate_private_key(ec.SECP256R1())
    pub = key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    auth = b"0123456789abcdef"
    data = {
        "endpoint": f"https://{host}/push/{path}",
        "keys": {"p256dh": _b64(pub), "auth": _b64(auth)},
    }
    return key, auth, data


def test_subscription_validation():
    _, _, good = _browser_sub("web.push.apple.com")
    assert notify.parse_subscription(good)["endpoint"] == good["endpoint"]
    bad_cases = [
        None,
        {},
        {**good, "endpoint": "http://fcm.googleapis.com/x"},  # https değil
        {**good, "endpoint": "https://kotu.example/push"},  # push servisi değil
        {**good, "endpoint": "https://fcm.googleapis.com.kotu.example/x"},
        {**good, "keys": {"p256dh": "kisa", "auth": good["keys"]["auth"]}},
        {**good, "keys": {"p256dh": good["keys"]["p256dh"]}},
    ]
    for case in bad_cases:
        with pytest.raises(ValueError):
            notify.parse_subscription(case)
    assert notify.device_label("Mozilla/5.0 (iPhone; CPU iPhone OS 18_0)") == "iPhone"
    assert notify.device_label("Mozilla/5.0 (X11; Linux x86_64)") == "Bilgisayar"


def test_subscriptions_are_private_and_deduplicated(push_dir):
    _, _, a = _browser_sub(path="a")
    notify.add_subscription(a, "https://site.example", "iPhone")
    notify.add_subscription(a, "https://site.example", "iPhone")  # aynı cihaz yeniden
    assert len(notify.subscriptions()) == 1
    assert (push_dir / "push_subs.json").stat().st_mode & 0o777 == 0o600
    for i in range(notify.MAX_SUBS + 3):
        notify.add_subscription(_browser_sub(path=f"x{i}")[2], "https://site.example")
    assert len(notify.subscriptions()) == notify.MAX_SUBS
    assert notify.remove_subscription(f"https://fcm.googleapis.com/push/x{notify.MAX_SUBS + 2}")
    assert not notify.remove_subscription("https://fcm.googleapis.com/push/yok")


def test_payload_is_encrypted_for_the_device_and_signed(push_dir):
    key, auth, data = _browser_sub()
    sub = notify.add_subscription(data, "https://site.example", "Android")
    url, body, headers = notify.request_for(sub, {"title": "x", "body": "ğüşiöç"}, notify._vapid())
    assert url == data["endpoint"]
    plain = http_ece.decrypt(body, private_key=key, auth_secret=auth, version="aes128gcm")
    assert json.loads(plain)["body"] == "ğüşiöç"
    assert b"g\xc3\xbc" not in body  # düz metin gitmez
    assert headers["Content-Encoding"] == "aes128gcm" and int(headers["TTL"]) > 0
    assert Vapid02.verify(headers["Authorization"])
    token = headers["Authorization"].split("t=")[1].split(",")[0]
    payload = token.split(".")[1]
    claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    # Kimlik olarak e-posta değil site adresi kullanılır
    assert claims["aud"] == "https://fcm.googleapis.com" and claims["sub"] == "https://site.example"
    # Anahtar çifti bir kez üretilir ve korunur
    assert notify.public_key() == notify.public_key()
    assert (push_dir / "push_vapid.json").stat().st_mode & 0o777 == 0o600


def test_send_counts_and_drops_expired(push_dir):
    _, _, a = _browser_sub(path="canli")
    _, _, b = _browser_sub(path="bitmis")
    _, _, c = _browser_sub(path="hata")
    for d in (a, b, c):
        notify.add_subscription(d, "https://site.example")
    with respx.mock(assert_all_called=True) as m:
        m.post(a["endpoint"]).mock(return_value=httpx.Response(201))
        m.post(b["endpoint"]).mock(return_value=httpx.Response(410))
        m.post(c["endpoint"]).mock(return_value=httpx.Response(500))
        res = notify.send({"title": "t", "body": "b"})
    assert res == {"sent": 1, "failed": 1, "removed": 1}
    assert {s["endpoint"] for s in notify.subscriptions()} == {a["endpoint"], c["endpoint"]}


def test_run_sends_each_alert_once(push_dir, monkeypatch):
    us = webdata.us_tickers()
    pf_path = push_dir / portfolio.FILE

    def holdings(stop):
        pf_path.write_text(json.dumps({"holdings": [{"symbol": us[0], "qty": 10, "stop": stop}]}))

    holdings(1e6)  # zarar-kes çoktan aşılmış
    sent: list[dict] = []

    def fake_send(payload, subs=None):
        sent.append(payload)
        return {"sent": 1, "failed": 0, "removed": 0}

    monkeypatch.setattr(notify, "send", fake_send)
    today = date(2026, 12, 20)
    # Abone yokken gönderilmiş sayılmaz: abone olunca mevcut uyarılar ilk kontrolde gelir
    out = notify.run(today)
    assert out["new"] >= 1 and not sent and not (push_dir / "push_sent.json").exists()
    notify.add_subscription(_browser_sub()[2], "https://site.example")
    out = notify.run(today)
    assert len(sent) == 1 and any("zarar-kes" in s for s in (sent[0]["title"], sent[0]["body"]))
    assert notify.run(today)["new"] == 0 and len(sent) == 1  # aynı durum tekrar gönderilmez
    times = ["2026-12-21T15:00:00+00:00", "2026-12-21T15:10:00+00:00", "2026-12-22T04:00:00+00:00"]
    clock = itertools.chain(times, itertools.repeat("2026-12-22T04:10:00+00:00"))
    monkeypatch.setattr(notify, "_now", lambda: next(clock))
    holdings(None)  # uyarı ortadan kalktı
    notify.run(today)
    holdings(1e6)  # 10 dakika sonra yeniden oluştu: eşik etrafında gidip gelme, bildirilmez
    assert notify.run(today)["new"] == 0 and len(sent) == 1
    holdings(None)
    notify.run(today)
    holdings(1e6)  # REARM_HOURS'tan uzun süre ortadan kalkmıştı: yeniden bildirilir
    notify.run(today)
    assert len(sent) == 2
    assert notify.status()["last_sent"] and notify.status()["devices"]

    # Hiçbir cihaza gitmezse gönderilmiş sayılmaz
    (push_dir / "push_sent.json").unlink()
    monkeypatch.setattr(notify, "send", lambda p, s=None: {"sent": 0, "failed": 1, "removed": 0})
    notify.run(today)
    assert not (push_dir / "push_sent.json").exists()
    assert notify.run(today, dry=True)["preview"]["title"]


def test_compose_groups_and_truncates():
    one = [{"title": "A düştü", "text": "ayrıntı", "tone": "neg"}]
    assert notify.compose(one) == {"title": "A düştü", "body": "ayrıntı", "url": "/portfoy"}
    many = [{"title": f"Uyarı {i} " + "x" * 80, "text": "", "tone": "warn"} for i in range(40)]
    msg = notify.compose(many)
    assert msg["title"] == "40 yeni portföy uyarısı" and len(msg["body"]) <= notify.MAX_BODY
    a = {"rule": "Sert günlük hareket", "symbol": "ABCD", "tone": "pos", "event": "2026-12-17"}
    b = {**a, "event": "2026-12-18"}
    assert notify.alert_key(a) != notify.alert_key(b)  # ertesi günün hareketi yeni olay


def test_push_endpoints(client, push_dir, monkeypatch):
    from app import main
    from fastapi.testclient import TestClient

    anon = TestClient(main.app)
    r = anon.get("/sw.js")
    assert r.status_code == 200 and "javascript" in r.headers["content-type"]
    assert r.headers["service-worker-allowed"] == "/" and "showNotification" in r.text
    m = anon.get("/manifest.webmanifest")
    assert m.status_code == 200 and m.json()["display"] == "standalone"
    assert anon.post("/bildirim/abone", json={}, follow_redirects=False).status_code == 303

    _, _, data = _browser_sub()
    r = client.post("/bildirim/abone", json=data, headers={"origin": "https://kotu.example"})
    assert r.status_code == 403
    r = client.post("/bildirim/abone", json={"endpoint": "https://kotu.example/x"})
    assert r.status_code == 400 and r.json()["ok"] is False
    r = client.post(
        "/bildirim/abone",
        json=data,
        headers={"user-agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0)"},
    )
    assert r.status_code == 200 and r.json()["devices"] == 1
    assert notify.subscriptions()[0]["device"] == "iPhone"

    page = client.get("/portfoy")
    assert page.status_code == 200 and 'id="push"' in page.text and "iPhone" in page.text
    assert f'data-key="{notify.public_key()}"' in page.text

    monkeypatch.setattr(notify, "send", lambda p, s=None: {"sent": 1, "failed": 0, "removed": 0})
    assert client.post("/bildirim/deneme").json()["sent"] == 1
    monkeypatch.setattr(notify, "send", lambda p, s=None: {"sent": 0, "failed": 1, "removed": 0})
    assert client.post("/bildirim/deneme").status_code == 502
    r = client.post("/bildirim/kapat", json={"endpoint": data["endpoint"]})
    assert r.json()["removed"] is True and not notify.subscriptions()
