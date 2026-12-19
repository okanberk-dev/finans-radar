"""Ortak test hazırlığı: web sitesi testleri için sentetik veri klasörü (ağa çıkmaz)."""

from __future__ import annotations

import pytest


@pytest.fixture(scope="session")
def site(tmp_path_factory):  # type: ignore[no-untyped-def]
    """Sentetik veriyle kurulmuş site: türetilmiş tablolar ve strateji testi hazır."""
    import webdata
    from app import analytics, backtest, config, db

    folder = webdata.build(tmp_path_factory.mktemp("webdata"))
    saved = {
        k: getattr(config, k) for k in ("DATA_DIR", "SITE_USER", "SITE_PASSWORD", "SESSION_SECRET")
    }
    saved_bt = (backtest.BASKET, backtest.MIN_CANDIDATES)
    config.DATA_DIR = folder
    config.SITE_USER, config.SITE_PASSWORD, config.SESSION_SECRET = "test", "test-parola", "s" * 32
    # Sentetik evren 30 hisse: sepet ve aday eşiği buna göre küçültülür
    backtest.BASKET, backtest.MIN_CANDIDATES = 5, 10
    db.reload()
    analytics.build_derived()
    db.reload()
    backtest.build()
    db.reload()
    yield folder
    for k, v in saved.items():
        setattr(config, k, v)
    backtest.BASKET, backtest.MIN_CANDIDATES = saved_bt
    db.reload()


@pytest.fixture(scope="session")
def client(site):  # type: ignore[no-untyped-def]
    from app import auth, main
    from fastapi.testclient import TestClient

    c = TestClient(main.app)
    c.cookies.set(auth.COOKIE, auth.make_token("test"))
    return c
