"""Temettü ve bedelsiz günleri (ADR-045): bülten kodu, son 12 ay özeti, sayfadaki cümleler."""

from __future__ import annotations

import shutil
from datetime import date

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from app import config, curves, db, payouts, plain, sectors, sync

AS_OF = date(2026, 12, 18)


@pytest.mark.parametrize(
    ("raw", "name"),
    [
        ("06", "Temettü"),
        ("6", "Temettü"),
        ("03", "Bedelsiz"),
        ("01-03", "Bedelli ve bedelsiz"),
        ("04", "Sermaye azaltımı"),
        ("99", "Kurumsal işlem"),
        (None, "Kurumsal işlem"),
    ],
)
def test_action_code_label(raw, name):  # type: ignore[no-untyped-def]
    assert payouts.label(raw) == name


def test_summary_counts_twelve_months_and_five_years():
    events = [
        (date(2026, 5, 14), "06", 0.97),
        (date(2026, 11, 4), "06", 0.98),
        (date(2025, 5, 14), "06", 0.95),
        (date(2023, 5, 15), "06", 1.0),
        (date(2019, 5, 15), "06", 0.9),  # beş yıldan eski
        (date(2026, 7, 1), "03", 0.5),  # bedelsiz temettü değildir
        (date(2026, 12, 21), "06", 0.9),  # verinin son gününden sonrası sayılmaz
    ]
    p = payouts.summarize(events, AS_OF)
    assert (p.count, p.last, p.years) == (2, date(2026, 11, 4), 3)
    assert p.share == pytest.approx(0.05) and p.shown_share == pytest.approx(0.05)
    # Küçük toplam tahmin hatasından ayırt edilemez: tutar yazılmaz
    assert payouts.summarize([(date(2026, 5, 14), "06", 0.985)], AS_OF).shown_share is None
    assert payouts.summarize([(date(2026, 7, 1), "03", 0.5)], AS_OF) == payouts.NONE


@pytest.mark.parametrize(
    ("paid", "index_years", "verdict", "words"),
    [
        (payouts.Paid(2, date(2026, 11, 4), 5, 0.05), 0, "Düzenli dağıtıyor", "yaklaşık %5 kadarı"),
        (payouts.Paid(1, date(2026, 5, 14), 2, 0.01), 0, "Dağıtıyor", "1 kez temettü ödedi"),
        (payouts.Paid(1, date(2026, 5, 14), 4, 0.01), 10, "Düzenli dağıtıyor", "14.05.2026"),
        (payouts.Paid(0, date(2025, 5, 14), 1, 0.0), 3, "Son 1 yılda dağıtmadı", "14.05.2025"),
        (payouts.NONE, 0, "Dağıtmıyor", "bir gün yok"),
    ],
)
def test_scorecard_sentence(monkeypatch, paid, index_years, verdict, words):  # type: ignore[no-untyped-def]
    monkeypatch.setattr(payouts, "paid", lambda symbol: paid)
    c = plain._dividend({"symbol": "X"}, "bist", sectors.Profile(None, index_years, None))
    assert c["verdict"] == verdict and words in c["text"]
    # Tahmin belirgin değilse tutar cümlede geçmez
    assert ("yaklaşık" in c["text"]) == (paid.shown_share is not None)


@pytest.fixture
def data(site, tmp_path):  # type: ignore[no-untyped-def]
    """Paylaşılan verinin değiştirilebilen kopyası."""
    folder = tmp_path / "data"
    shutil.copytree(site, folder)
    config.DATA_DIR = folder
    db.reload()
    yield folder
    config.DATA_DIR = site
    db.reload()


def test_history_and_notes_follow_the_data(data):  # type: ignore[no-untyped-def]
    days = payouts.history("AAA01")
    assert days[0] == {"date": date(2026, 5, 14), "label": "Temettü"} and len(days) == 7
    assert payouts.history("BBB02")[0]["label"] == "Bedelsiz"
    p = payouts.paid("AAA01")
    assert (p.count, p.years) == (1, 5) and p.share == pytest.approx(0.045)
    assert payouts.paid("CCC03") == payouts.NONE
    assert "yaklaşık olarak dahil" in curves.stock("bist", "AAA01").note
    # İşaretler gelmeden önce: temettü bilgisi "yok" değil "bilinmiyor"dur, getiri notu bunu söyler
    (data / "bist_actions.parquet").unlink()
    db.reload()
    assert payouts.paid("AAA01") is None
    assert {r["label"] for r in payouts.history("AAA01")} == {None}  # gün belli, türü bilinmiyor
    assert "Temettüler dahil değil" in curves.stock("bist", "AAA01").note


def test_action_without_a_date_is_ignored(data, client):  # type: ignore[no-untyped-def]
    path = data / "bist_actions.parquet"
    rows = pq.read_table(path).to_pylist()
    rows.append({**rows[0], "date": None})
    pq.write_table(pa.Table.from_pylist(rows), path)
    db.reload()
    assert payouts.paid("AAA01").count == 1
    assert client.get("/bist/AAA01").status_code == 200


def test_note_waits_for_the_prices(data):  # type: ignore[no-untyped-def]
    """Günler gelmiş ama fiyatlar eski senkrondan kalmış: getiri notu "dahil" dememeli."""
    path = data / "bist_prices.parquet"
    t = pq.read_table(path)
    i = t.schema.get_field_index("corporate_action_day")
    pq.write_table(t.set_column(i, "corporate_action_day", pa.array([False] * len(t))), path)
    db.reload()
    assert payouts.paid("AAA01").count == 1  # günler yine de gösterilir
    assert not payouts.adjusted() and "Temettüler dahil değil" in payouts.note()


def test_stock_page_names_the_payment_days(client):  # type: ignore[no-untyped-def]
    page = client.get("/bist/AAA01").text
    assert "14.05.2026 · Temettü" in page
    assert "Son 12 ayda 1 kez temettü ödedi, sonuncusu 14.05.2026." in page
    assert "yılda düzenli ödeyenler listesinde" in page or "Son 5 yılın 5 yılında" in page


def test_new_column_not_deployed_yet_is_not_an_error(monkeypatch, tmp_path):  # type: ignore[no-untyped-def]
    """Site pipeline'dan önce yayına çıkarsa: sütun yoksa tablo "henüz yok" sayılır, hata sayılmaz."""

    def fail(name, sql):  # type: ignore[no-untyped-def]
        raise RuntimeError("[UNRESOLVED_COLUMN.WITH_SUGGESTION] `corporate_action`")

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config, "databricks_configured", lambda: True)
    monkeypatch.setattr(sync, "_download", fail)
    meta = sync.sync_all(["bist_actions", "bist_prices"])
    assert meta["tables"]["bist_actions"] == {"error": None, "missing": True}
    assert "UNRESOLVED_COLUMN" in meta["tables"]["bist_prices"]["error"]
