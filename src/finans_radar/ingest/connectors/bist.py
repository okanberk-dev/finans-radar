"""Borsa İstanbul'un herkese açık veri dosyaları (borsaistanbul.com).

Dosya yolları Borsa İstanbul'un yayımladığı "VerilerDosyaIsimleri" listesinden alınmıştır
(https://borsaistanbul.com/files/DataFilePaths.zip). robots.txt bu yolları kapatmıyor.

Not: Borsa İstanbul'un telif sayfası içeriğin izinsiz saklanmasını kısıtlıyor. Bu kaynak,
repo sahibinin kararıyla yalnızca kişisel ve ticari olmayan analiz için kullanılır;
veriler yalnızca özel Databricks volume'unda tutulur, repoya ve başka yere konmaz
(bkz. docs/DECISIONS.md ADR-006).
"""

from __future__ import annotations

import io
import logging
import re
import zipfile
from collections.abc import Iterator
from datetime import date

import pandas as pd

from finans_radar.core.frames import conform, snake
from finans_radar.ingest.base import Batch, Connector, Dataset, FetchContext, business_days
from finans_radar.ingest.registry import register

log = logging.getLogger(__name__)

BASE = "https://www.borsaistanbul.com"

# Günlük pay piyasası bülteni kolonları (snake_case başlık -> bizim ad)
EQUITY_COLUMNS = {
    "tarih": "trade_date",
    "islem_kodu": "code",
    "bulten_adi": "name",
    "pazar_grubu": "market_group",
    "a_b_c_d_grubu": "market_group",
    "pazar": "market",
    "yapisal_bazda_piyasa_alt_bolumu": "market_sub",
    "enstruman_grubu": "instrument_group",
    "enstruman_tipi": "instrument_type",
    "islem_yontemi": "trading_method",
    "bist_100_endeks": "in_bist100",
    "bist_30_endeks": "in_bist30",
    "bist_katilim_tum_endeks": "in_participation_all",
    "brut_takas": "gross_settlement",
    "ozsermaye_hali": "corporate_action",
    "gecici_durdurma": "suspended",
    "onceki_kapanis_fiyati": "prev_close",
    "acilis_fiyati": "open",
    "en_dusuk_fiyat": "low",
    "en_yuksek_fiyat": "high",
    "kapanis_fiyati": "close",
    "degisim": "change_pct",
    "a_o_f": "vwap",
    "toplam_islem_hacmi": "traded_value",
    "toplam_islem_adedi": "traded_volume",
    "toplam_sozlesme_sayisi": "num_trades",
    "referans_fiyat": "reference_price",
    "aciga_satis_islem_hacmi": "short_sale_value",
}

EQUITY_SCHEMA = {
    "trade_date": "date",
    "code": "string",
    "symbol": "string",
    "name": "string",
    "market_group": "string",
    "market": "string",
    "market_sub": "string",
    "instrument_group": "string",
    "instrument_type": "string",
    "trading_method": "string",
    "in_bist100": "long",
    "in_bist30": "long",
    "in_participation_all": "long",
    "gross_settlement": "long",
    "corporate_action": "string",
    "suspended": "long",
    "prev_close": "double",
    "open": "double",
    "low": "double",
    "high": "double",
    "close": "double",
    "change_pct": "double",
    "vwap": "double",
    "traded_value": "double",
    "traded_volume": "double",
    "num_trades": "double",
    "reference_price": "double",
    "short_sale_value": "double",
}

KEEP_GROUPS = {"EQT", "ETF"}

INDEX_SCHEMA = {
    "index_kind": "string",
    "index_code": "string",
    "index_name": "string",
    "index_name_en": "string",
    "currency": "string",
    "date": "date",
    "close": "double",
    "open": "double",
    "low": "double",
    "high": "double",
}

MEMBER_SCHEMA = {
    "date": "date",
    "constituent_code": "string",
    "symbol": "string",
    "constituent_name": "string",
    "index_code": "string",
    "index_name": "string",
}

GOLD_SCHEMA = {
    "date": "date",
    "metal": "string",
    "stat": "string",
    "unit": "string",
    "value_all": "double",
    "value_standard": "double",
    "value_non_standard": "double",
}

TLREF_SCHEMA = {
    "date": "date",
    "index_code": "string",
    "close": "double",
    "low": "double",
    "high": "double",
}

METALS = {"ALTIN", "GÜMÜŞ", "PLATİN", "PALADYUM"}


def parse_equity_bulletin(raw_csv: bytes) -> pd.DataFrame:
    """thb*.csv: 1. satır Türkçe başlık, 2. satır İngilizce başlık, ';' ayraç, cp1254."""
    df = pd.read_csv(
        io.BytesIO(raw_csv),
        sep=";",
        skiprows=[1],
        encoding="cp1254",
        dtype=str,
        keep_default_na=False,
    )
    df.columns = [snake(c) for c in df.columns]
    df = df.rename(columns={k: v for k, v in EQUITY_COLUMNS.items() if k in df.columns})
    df = df.loc[:, ~df.columns.duplicated()]
    if "instrument_group" in df.columns:
        df = df[df["instrument_group"].isin(KEEP_GROUPS)]
    df["symbol"] = df["code"].str.split(".").str[0]
    return conform(df, EQUITY_SCHEMA)


# 1998-12 ile 2015-11 arası bültenler: iki seans, her seans ayrı zip içinde .xls
# (thb{tarih}1.zip -> 1. seans, thb{tarih}2.zip -> 2. seans). Her pazar ayrı sayfada
# ("N1- 1", "L2- 3" gibi), başlık satırında "...KODU" hücresi bulunur.
LEGACY_SHEET = re.compile(r"^[A-Z]\d-\s*\d+$")
LEGACY_CODE = re.compile(r"^[A-Z0-9]+\.[A-Z]+$")
LEGACY_COLUMNS = {
    "onceki_kapanis_fiyati": "prev_close",
    "acilis_fiyati": "open",
    "en_dusuk_fiyat": "low",
    "en_yuksek_fiyat": "high",
    "kapanis_fiyati": "close",
    "toplam_islem_hacmi": "traded_value",
    "toplam_islem_adedi": "traded_volume",
    "toplam_sozlesme_sayisi": "num_trades",
}
LEGACY_GROUPS = {"E": "EQT", "F": "ETF"}
# 1 Ocak 2005 YTL geçişi: eski bültenlerde fiyat 1.000 TL nominal pay başına eski TL,
# hacim eski TL. Yeni birime: fiyat / 1.000, tutar / 1.000.000, adet / 1.000.
REDENOMINATION_DAY = date(2005, 1, 1)


def parse_legacy_session(sheets: dict[str, pd.DataFrame]) -> pd.DataFrame:
    """Bir seans dosyasının tüm pazar sayfalarındaki pay satırları."""
    frames = []
    for sheet_name, raw in sheets.items():
        if not LEGACY_SHEET.match(sheet_name.strip()):
            continue
        header_idx = next(
            (
                i
                for i, row in raw.iterrows()
                if any(isinstance(v, str) and "KODU" in v.upper() for v in row.tolist())
            ),
            None,
        )
        if header_idx is None:
            continue
        title = next(
            (
                v.strip()
                for v in raw.iloc[:header_idx, 0].tolist()
                if isinstance(v, str) and "PİYASA" in v.upper()
            ),
            None,
        )
        cols = [
            snake(v) if isinstance(v, str) else f"_c{j}" for j, v in enumerate(raw.loc[header_idx])
        ]
        body = raw.loc[header_idx + 1 :].copy()
        body.columns = cols
        code_col = next(c for c in cols if c.endswith("kodu"))
        name_col = next((c for c in cols if c.endswith("adi")), None)
        body = body[
            body[code_col].map(lambda v: isinstance(v, str) and bool(LEGACY_CODE.match(v.strip())))
        ]
        if body.empty:
            continue
        out = pd.DataFrame({"code": body[code_col].str.strip()})
        out["name"] = body[name_col].astype(str).str.strip() if name_col else None
        for src, dst in LEGACY_COLUMNS.items():
            out[dst] = pd.to_numeric(body[src], errors="coerce") if src in body.columns else None
        out["market"] = title
        out["market_sub"] = sheet_name.strip()[0]
        frames.append(out)
    if not frames:
        return pd.DataFrame(
            columns=["code", "name", *LEGACY_COLUMNS.values(), "market", "market_sub"]
        )
    return pd.concat(frames, ignore_index=True).drop_duplicates("code")


def combine_legacy_sessions(
    s1: pd.DataFrame | None, s2: pd.DataFrame | None, day: date
) -> pd.DataFrame:
    """İki seansı tek gün sonu satırına indirger (açılış 1. seans, kapanış son işlem gören seans)."""
    text_cols = ["name", "market", "market_sub"]
    empty = pd.DataFrame(columns=["code", *text_cols, *LEGACY_COLUMNS.values()])
    a = (s1 if s1 is not None else empty).set_index("code")
    b = (s2 if s2 is not None else empty).set_index("code")
    codes = a.index.union(b.index)
    a, b = a.reindex(codes), b.reindex(codes)

    def col(df: pd.DataFrame, name: str) -> pd.Series:
        s = df[name] if name in df.columns else pd.Series(index=codes, dtype="float64")
        s = pd.to_numeric(s, errors="coerce")
        return s.where(s > 0)  # 0 = o seansta işlem yok

    out = pd.DataFrame(index=codes)
    for name in text_cols:
        out[name] = a[name].combine_first(b[name]) if name in a and name in b else None
    out["prev_close"] = col(a, "prev_close").fillna(col(b, "prev_close"))
    out["open"] = col(a, "open").fillna(col(b, "open"))
    out["low"] = pd.concat([col(a, "low"), col(b, "low")], axis=1).min(axis=1)
    out["high"] = pd.concat([col(a, "high"), col(b, "high")], axis=1).max(axis=1)
    out["close"] = col(b, "close").fillna(col(a, "close"))
    for name in ("traded_value", "traded_volume", "num_trades"):
        out[name] = col(a, name).fillna(0) + col(b, name).fillna(0)
    out = out.reset_index().rename(columns={"index": "code"})
    if day < REDENOMINATION_DAY:
        for name in ("prev_close", "open", "low", "high", "close"):
            out[name] = out[name] / 1_000
        out["traded_value"] = out["traded_value"] / 1_000_000
        out["traded_volume"] = out["traded_volume"] / 1_000
    out["vwap"] = (out["traded_value"] / out["traded_volume"]).where(out["traded_volume"] > 0)
    out["change_pct"] = (out["close"] / out["prev_close"] - 1) * 100
    out["trade_date"] = pd.Timestamp(day)
    suffix = out["code"].str.split(".").str[1]
    out["instrument_group"] = suffix.map(LEGACY_GROUPS)
    out = out[out["instrument_group"].notna() & out["close"].notna()]
    out["symbol"] = out["code"].str.split(".").str[0]
    return conform(out, EQUITY_SCHEMA)


def parse_legacy_zip(content: bytes) -> pd.DataFrame:
    _, xls = _unzip_first(content, (".xls",))
    return parse_legacy_session(pd.read_excel(io.BytesIO(xls), sheet_name=None, header=None))


def parse_index_csv(raw: bytes, kind: str) -> pd.DataFrame:
    df = pd.read_csv(io.BytesIO(raw), sep=";", skiprows=[1], encoding="cp1254", dtype=str)
    df.columns = [snake(c) for c in df.columns]
    df = df.rename(
        columns={
            "endeks_kodu": "index_code",
            "endeksler": "index_name",
            "endekslerin_ingilizce_isimleri": "index_name_en",
            "kur_turu": "currency",
            "tarih": "date",
            "kapanis": "close",
            "acilis": "open",
            "en_dusuk": "low",
            "en_yuksek": "high",
        }
    )
    df["date"] = pd.to_datetime(df["date"], format="%d/%m/%Y", errors="coerce")
    df["index_kind"] = kind
    return conform(df, INDEX_SCHEMA)


def parse_index_members(raw: bytes) -> pd.DataFrame:
    df = pd.read_csv(io.BytesIO(raw), sep=";", skiprows=[1], encoding="cp1254", dtype=str)
    df = df.iloc[:, :6]
    df.columns = ["constituent_code", "constituent_name", "index_code", "index_name", "_en", "date"]
    df["date"] = pd.to_datetime(df["date"], format="%d/%m/%Y", errors="coerce")
    df["symbol"] = df["constituent_code"].str.split(".").str[0]
    return conform(df, MEMBER_SCHEMA)


def parse_gold_bulletin(xlsx: bytes, bulletin_date: date) -> pd.DataFrame:
    """Kıymetli Madenler bülteni: 'T+0 Fiyat İstatistikleri' sayfasındaki fiyat tablosu."""
    sheets = pd.read_excel(io.BytesIO(xlsx), sheet_name=None, header=None)
    name = next((n for n in sheets if "fiyat" in n.lower() and "t+0" in n.lower()), None)
    name = name or next((n for n in sheets if "fiyat" in n.lower()), None)
    if name is None:
        raise ValueError(f"Fiyat sayfası bulunamadı: {list(sheets)}")
    records = []
    metal = None
    stat = None
    for _, row in sheets[name].iterrows():
        cells = [None if pd.isna(v) else v for v in row.tolist()]
        cells += [None] * (6 - len(cells))
        label, unit = cells[1], cells[2]
        if isinstance(label, str) and label.strip().upper() in METALS:
            metal, stat = label.strip().upper(), None
            continue
        if isinstance(label, str) and label.strip():
            stat = label.strip()
        if metal and stat and isinstance(unit, str) and "/" in unit:
            records.append(
                {
                    "date": bulletin_date,
                    "metal": metal,
                    "stat": stat,
                    "unit": unit.strip(),
                    "value_all": cells[3],
                    "value_standard": cells[4],
                    "value_non_standard": cells[5],
                }
            )
    if not records:
        raise ValueError("Bültende fiyat satırı bulunamadı")
    return conform(pd.DataFrame(records), GOLD_SCHEMA)


def parse_tlref_index(raw: bytes) -> pd.DataFrame:
    text = raw.decode("utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("cp1254")
    df = pd.read_csv(io.StringIO(text), sep=";", dtype=str)
    df = df.iloc[:, [0, 1, 6, 7, 8]]
    df.columns = ["date", "index_code", "close", "low", "high"]
    df["date"] = pd.to_datetime(df["date"].str.strip(), format="%d.%m.%Y", errors="coerce")
    return conform(df, TLREF_SCHEMA)


def _unzip_first(
    data: bytes, suffixes: tuple[str, ...], prefer: str | None = None
) -> tuple[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        names = [
            n for n in zf.namelist() if n.lower().endswith(suffixes) and "__macosx" not in n.lower()
        ]
        if prefer:
            names.sort(key=lambda n: prefer.lower() not in n.lower())
        if not names:
            raise ValueError(f"Zip içinde {suffixes} yok: {zf.namelist()}")
        return names[0], zf.read(names[0])


@register
class BorsaIstanbul(Connector):
    name = "bist"
    description = "Borsa İstanbul açık veri dosyaları (pay bülteni, endeksler, kıymetli madenler)"
    datasets = {
        "equity_daily": Dataset(
            "equity_daily",
            "Pay piyasası günlük bülteni: tüm hisse ve ETF'lerin gün sonu verisi",
            "daily",
            lookback_days=10,
            backfill_start=date(1998, 12, 1),
        ),
        "indices_daily": Dataset(
            "indices_daily", "Tüm BIST pay endekslerinin günlük kapanışı (fiyat ve getiri)", "daily"
        ),
        "index_members": Dataset(
            "index_members", "Endeks bileşenleri (günlük anlık görüntü)", "daily"
        ),
        "gold_daily": Dataset(
            "gold_daily",
            "Kıymetli Madenler Piyasası günlük bülteni: altın/gümüş fiyatları",
            "daily",
            lookback_days=10,
            backfill_start=date(2018, 7, 2),
        ),
        "tlref_index": Dataset(
            "tlref_index", "BIST TLREF endeksi (gecelik TL faiz getirisi, 2019'dan)", "daily"
        ),
    }

    def fetch(self, dataset: str, ctx: FetchContext) -> Iterator[Batch]:
        return getattr(self, f"_fetch_{dataset}")(ctx)

    def _daily_files(self, ctx: FetchContext, url_for, parse) -> Iterator[Batch]:
        for day in sorted(business_days(ctx.start, ctx.end), reverse=True):
            key = f"date={day.isoformat()}"
            if ctx.should_skip(key):
                continue
            try:
                resp = self.http.get(url_for(day), allow_404=True)
                if resp is None:
                    continue  # tatil ya da dosya henüz yayımlanmadı
                yield Batch(parse(resp.content, day), key)
            except Exception as exc:
                yield Batch(None, key, error=f"{type(exc).__name__}: {exc}")

    def _fetch_equity_daily(self, ctx: FetchContext) -> Iterator[Batch]:
        def url(day: date, session: int = 1) -> str:
            return f"{BASE}/data/thb/{day:%Y}/{day:%m}/thb{day:%Y%m%d}{session}.zip"

        def parse(content: bytes, day: date) -> pd.DataFrame:
            with zipfile.ZipFile(io.BytesIO(content)) as zf:
                is_csv = any(n.lower().endswith(".csv") for n in zf.namelist())
            if is_csv:  # 2015-12'den beri tek seans, CSV
                df = parse_equity_bulletin(_unzip_first(content, (".csv",))[1])
                # Bültenin günü dosya adındaki gündür. Tarih sütunu bazı bültenlerde boş, bazılarında
                # farklı biçimde ('8.06.2020'); sütuna güvenilmez.
                df["trade_date"] = day
                return df
            s2 = self.http.get(url(day, 2), allow_404=True)
            return combine_legacy_sessions(
                parse_legacy_zip(content), parse_legacy_zip(s2.content) if s2 else None, day
            )

        yield from self._daily_files(ctx, url, parse)

    def _fetch_gold_daily(self, ctx: FetchContext) -> Iterator[Batch]:
        def url(day: date) -> str:
            return f"{BASE}/data/kmpbltn/{day:%Y}/{day:%m}/KMP{day:%Y%m%d}.zip"

        def parse(content: bytes, day: date) -> pd.DataFrame:
            raw = _unzip_first(content, (".xlsx", ".xls"), prefer="BISTECH")[1]
            return parse_gold_bulletin(raw, day)

        yield from self._daily_files(ctx, url, parse)

    def _fetch_indices_daily(self, ctx: FetchContext) -> Iterator[Batch]:
        resp = self.http.get(f"{BASE}/datum/PayEndeksleri.zip")
        frames = []
        with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
            for name in zf.namelist():
                if name.lower().endswith(".csv"):
                    kind = "return" if "getiri" in name.lower() else "price"
                    frames.append(parse_index_csv(zf.read(name), kind))
        df = pd.concat(frames, ignore_index=True)
        yield Batch(df, f"date={max(df['date'].dropna()).isoformat()}")

    def _fetch_index_members(self, ctx: FetchContext) -> Iterator[Batch]:
        df = parse_index_members(self.http.get(f"{BASE}/datum/hisse_endeks_ds.csv").content)
        yield Batch(df, f"date={max(df['date'].dropna()).isoformat()}")

    def _fetch_tlref_index(self, ctx: FetchContext) -> Iterator[Batch]:
        resp = self.http.get(f"{BASE}/datum/BISTTLREFENDEKSI_D.zip")
        df = parse_tlref_index(_unzip_first(resp.content, (".csv",))[1])
        yield Batch(df, f"snapshot={date.today().isoformat()}")
