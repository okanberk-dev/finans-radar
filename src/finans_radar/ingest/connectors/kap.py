"""KAP (Kamuyu Aydınlatma Platformu): şirket listesi ve finansal raporlar.

Finansal raporlar: bildirim arama API'si ile tarih aralığındaki tüm "Finansal Rapor"
bildirimleri listelenir, her bildirim sayfasındaki XBRL tabloları ayrıştırılır.
Her rapor ayrı dosyaya yazılır (`disclosure=<id>`), daha önce indirilenler atlanır.
Tek çalıştırmada en fazla KAP_MAX_REPORTS rapor indirilir; geçmiş kademeli dolar.

Rapor takvimi (`report_dates`): aynı aramanın listesi, rapor sayfası indirilmeden. Bilanço
sonrası kayma stratejisi yalnızca yayım zamanına bakar; ay başına birkaç istekle bütün
şirketlerin takvimi gelir (ADR-043).

KAP, yoğun taleplerin site yerine sözleşmeli API'den karşılanmasını istiyor; bu yüzden
hacim düşük tutulur (istekler arası 5 sn, günlük üst sınır).
"""

from __future__ import annotations

import io
import logging
import re
from collections.abc import Callable, Iterator
from datetime import date, datetime, timedelta

import pandas as pd
from bs4 import BeautifulSoup

from finans_radar.core.frames import conform
from finans_radar.ingest.base import Batch, Connector, Dataset, FetchContext, month_starts
from finans_radar.ingest.registry import register

log = logging.getLogger(__name__)

SEARCH_URL = "https://www.kap.org.tr/tr/api/disclosure/members/byCriteria"
DISCLOSURE_URL = "https://www.kap.org.tr/tr/Bildirim/{index}"
FINANCIAL_REPORT_SUBJECT = "4028328c594bfdca01594c0af9aa0057"
WINDOW_DAYS = 31
# Kapsam turu: son iki çeyreğin raporları (dönem sonundan 70-100 gün sonra yayımlanır)
COVERAGE_DAYS = 200
MAX_CONSECUTIVE_FAILURES = 3
SEARCH_SPLIT_AT = 1000
SEARCH_CAP = 2000  # KAP aramasının verdiği en çok kayıt; tek günde bu kadarsa liste eksik olabilir

COMPANIES_URL = "https://www.kap.org.tr/tr/api/company/generic/excel/IGS/A"
COMPANY_SCHEMA = {"symbol": "string", "name": "string", "city": "string", "auditor": "string"}

REPORT_SCHEMA = {
    "disclosure_index": "long",
    "stock_codes": "string",
    "company": "string",
    "year": "long",
    "period_type": "string",
    "period": "long",
    "publish_ts": "timestamp",
    "currency": "string",
    "scale": "double",
    "consolidation": "string",
    "role": "string",
    "row_no": "long",
    "label": "string",
    "col_no": "long",
    "col_header": "string",
    "value": "double",
}

_ROW_CLASS = re.compile(r"_role_.*data-input-row")
_VALUE_CLASS = re.compile(r"taxonomy-context-value")
_LABEL_CLASS = "gwt-Label multi-language-content content-tr"


def parse_companies_excel(xlsx: bytes) -> pd.DataFrame:
    """KAP şirket listesi: başlık satırı 'Kod' ile başlar, harf ayraç satırları atılır."""
    raw = pd.read_excel(io.BytesIO(xlsx), header=None, dtype=str)
    header = next(i for i in range(min(10, len(raw))) if str(raw.iat[i, 0]).strip() == "Kod")
    df = raw.iloc[header + 1 :, :4]
    df.columns = ["symbol", "name", "city", "auditor"]
    df = df[df["name"].notna()]
    return conform(df, COMPANY_SCHEMA)


def parse_number(text: str | None) -> float | None:
    """KAP sayı biçimi: '85.290' -> 85290, '1.234,56' -> 1234.56, '(1.234)' -> -1234."""
    if text is None:
        return None
    t = text.strip().replace("\xa0", "").replace(" ", "")
    if not t or t in {"-", "—"}:
        return None
    negative = t.startswith("(") and t.endswith(")")
    t = t.strip("()").replace(".", "").replace(",", ".")
    try:
        value = float(t)
    except ValueError:
        return None
    return -value if negative else value


def parse_scale(page_text: str) -> tuple[str | None, float | None]:
    m = re.search(r"Sunum Para Birimi\s+([\d.]*)\s*([A-ZÇĞİÖŞÜ]{2,4})", page_text)
    if not m:
        return None, None
    scale = float(m.group(1).replace(".", "")) if m.group(1) else 1.0
    return m.group(2), scale


def parse_report_html(html: str, meta: dict) -> pd.DataFrame:
    soup = BeautifulSoup(html, "lxml")
    text = soup.get_text(" ", strip=True)
    currency, scale = parse_scale(text)
    cons = re.search(r"Finansal Tablo Niteliği\s+(\w+)", text)
    rows = []
    for table in soup.find_all("table", class_="financial-table"):
        role = next((c[4:] for c in table.get("class", []) if c.startswith("tbl_")), None)
        headers = [
            re.split(r"Current|Previous", h.get_text(" ", strip=True))[0].strip()
            for h in table.find_all("td", class_="context-header")
        ]
        for row_no, tr in enumerate(table.find_all("tr", class_=_ROW_CLASS)):
            label_el = tr.find(class_=_LABEL_CLASS)
            if label_el is None:
                continue
            label = " ".join(label_el.get_text(" ", strip=True).split())
            for col_no, td in enumerate(tr.find_all("td", class_=_VALUE_CLASS)):
                value = parse_number(td.get_text(strip=True))
                if value is None:
                    continue
                rows.append(
                    {
                        "role": role,
                        "row_no": row_no,
                        "label": label,
                        "col_no": col_no,
                        "col_header": headers[col_no] if col_no < len(headers) else None,
                        "value": value,
                    }
                )
    df = pd.DataFrame(rows)
    if df.empty:
        return conform(df, REPORT_SCHEMA)
    df["disclosure_index"] = meta.get("disclosureIndex")
    df["stock_codes"] = meta.get("stockCodes")
    df["company"] = meta.get("kapTitle")
    df["year"] = meta.get("year")
    df["period_type"] = meta.get("ruleType") or meta.get("ruleTypeTerm")
    df["period"] = meta.get("period")
    publish = meta.get("publishDate")
    df["publish_ts"] = (
        pd.Timestamp(datetime.strptime(publish, "%d.%m.%Y %H:%M:%S"), tz="Europe/Istanbul")
        if publish
        else None
    )
    df["currency"] = currency
    df["scale"] = scale
    df["consolidation"] = cons.group(1) if cons else None
    return conform(df, REPORT_SCHEMA)


DISCLOSURE_CLASSES = ("ODA", "DG")
# özel durum açıklamaları ve diğer bildirimler
DISCLOSURE_SCHEMA = {
    "disclosure_index": "long",
    "publish_ts": "timestamp",
    "stock_codes": "string",
    "company": "string",
    "subject": "string",
    "summary": "string",
    "disclosure_class": "string",
    "disclosure_type": "string",
    "disclosure_category": "string",
    "is_late": "long",
    "attachment_count": "long",
    "url": "string",
}


def parse_disclosure_list(items: list[dict]) -> pd.DataFrame:
    rows = [
        {
            "disclosure_index": d.get("disclosureIndex"),
            "publish_ts": d.get("publishDate"),
            "stock_codes": d.get("stockCodes"),
            "company": d.get("kapTitle"),
            "subject": d.get("subject"),
            "summary": d.get("summary"),
            "disclosure_class": d.get("disclosureClass"),
            "disclosure_type": d.get("disclosureType"),
            "disclosure_category": d.get("disclosureCategory"),
            "is_late": int(bool(d.get("isLate"))),
            "attachment_count": d.get("attachmentCount"),
            "url": DISCLOSURE_URL.format(index=d.get("disclosureIndex")),
        }
        for d in items
        if d.get("stockCodes") and not d.get("fundCode")
    ]
    df = pd.DataFrame(rows, columns=list(DISCLOSURE_SCHEMA))
    # KAP saatleri İstanbul saatidir
    df["publish_ts"] = pd.to_datetime(
        df["publish_ts"], format="%d.%m.%Y %H:%M:%S", errors="coerce"
    ).dt.tz_localize("Europe/Istanbul")
    return conform(df.drop_duplicates("disclosure_index"), DISCLOSURE_SCHEMA)


REPORT_DATE_SCHEMA = {
    "disclosure_index": "long",
    "publish_ts": "timestamp",
    "stock_codes": "string",
    "company": "string",
    "subject": "string",
    "year": "long",
    "period": "long",
    "period_type": "string",
}


def parse_report_dates(items: list[dict]) -> pd.DataFrame:
    """Şirketlerin finansal rapor bildirimleri: kim, hangi dönem, ne zaman (içerik yok).

    FR sınıfında faaliyet raporu ve sorumluluk beyanı da vardır; yalnızca konusu "Finansal Rapor"
    ile başlayanlar alınır. Fon bildirimleri dışarıda kalır."""
    rows = [
        {
            "disclosure_index": d.get("disclosureIndex"),
            "publish_ts": d.get("publishDate"),
            "stock_codes": d.get("stockCodes"),
            "company": d.get("kapTitle"),
            "subject": d.get("subject"),
            "year": d.get("year"),
            "period": d.get("period"),
            "period_type": d.get("ruleType"),
        }
        for d in items
        if d.get("stockCodes")
        and not d.get("fundCode")
        and str(d.get("subject") or "").startswith("Finansal Rapor")
    ]
    df = pd.DataFrame(rows, columns=list(REPORT_DATE_SCHEMA))
    df["publish_ts"] = pd.to_datetime(
        df["publish_ts"], format="%d.%m.%Y %H:%M:%S", errors="coerce"
    ).dt.tz_localize("Europe/Istanbul")
    return conform(df.drop_duplicates("disclosure_index"), REPORT_DATE_SCHEMA)


@register
class KAP(Connector):
    name = "kap"
    description = "KAP şirket listesi ve finansal raporlar"
    datasets = {
        "companies": Dataset("companies", "BIST şirket listesi (KAP)", "weekly"),
        "disclosures": Dataset(
            "disclosures",
            "Şirket bildirimleri: özel durum açıklamaları ve diğer bildirimler (başlık, özet, bağlantı)",
            "daily",
            lookback_days=3,
            backfill_start=date(2019, 1, 1),
        ),
        "financial_reports": Dataset(
            "financial_reports",
            "Finansal rapor bildirimlerinden bilanço, gelir tablosu ve nakit akışı kalemleri",
            "daily",
            lookback_days=21,
            backfill_start=date(2014, 1, 1),
        ),
        "report_dates": Dataset(
            "report_dates",
            "Finansal rapor takvimi: hangi şirket hangi dönemi ne zaman yayımladı (içerik indirilmez)",
            "daily",
            lookback_days=14,
            backfill_start=date(2009, 6, 1),
        ),
    }

    def fetch(self, dataset: str, ctx: FetchContext) -> Iterator[Batch]:
        return getattr(self, f"_fetch_{dataset}")(ctx)

    def _fetch_companies(self, ctx: FetchContext) -> Iterator[Batch]:
        df = parse_companies_excel(self.http.get(COMPANIES_URL).content)
        yield Batch(df, f"snapshot={date.today().isoformat()}")

    def _search(
        self,
        start: date,
        end: date,
        disclosure_class: str = "FR",
        subjects: tuple[str, ...] = (FINANCIAL_REPORT_SUBJECT,),
    ) -> list[dict]:
        payload = {
            "fromDate": start.isoformat(),
            "toDate": end.isoformat(),
            "disclosureClass": disclosure_class,
            "subjectList": list(subjects),
            "mkkMemberOidList": [],
            "inactiveMkkMemberOidList": [],
            "bdkMemberOidList": [],
            "fromSrc": False,
            "disclosureIndexList": [],
        }
        found = self.http.post(SEARCH_URL, json=payload).json() or []
        if len(found) >= SEARCH_SPLIT_AT and start < end:
            # Olası sonuç sınırına karşı pencereyi ikiye böl
            mid = start + (end - start) // 2
            return self._search(
                mid + timedelta(days=1), end, disclosure_class, subjects
            ) + self._search(start, mid, disclosure_class, subjects)
        if len(found) >= SEARCH_CAP:
            log.warning(
                "KAP: %s günü %s sınıfında %d kayıt; liste kesilmiş olabilir",
                start,
                disclosure_class,
                len(found),
            )
        return found

    def _fetch_disclosures(self, ctx: FetchContext) -> Iterator[Batch]:
        """Şirket bildirimleri (haber akışı): haftalık aramalarla, iki sınıf."""

        def month(lo: date, hi: date) -> pd.DataFrame:
            items: list[dict] = []
            day = lo
            while day <= hi:
                stop = min(hi, day + timedelta(days=6))
                for cls in DISCLOSURE_CLASSES:
                    items.extend(self._search(day, stop, cls, ()))
                day = stop + timedelta(days=1)
            return parse_disclosure_list(items)

        return self._monthly(ctx, month)

    def _fetch_report_dates(self, ctx: FetchContext) -> Iterator[Batch]:
        """Finansal rapor takvimi. Konu süzgeci boştur: 2010-2014'te konu kimliğiyle arama sonuç
        vermiyor. Yoğun aylarda _search pencereyi kendisi böler."""
        return self._monthly(ctx, lambda lo, hi: parse_report_dates(self._search(lo, hi, "FR", ())))

    def _monthly(
        self, ctx: FetchContext, load: Callable[[date, date], pd.DataFrame]
    ) -> Iterator[Batch]:
        """Ay ay dosyalar (`month=YYYY-MM`), yeniden eskiye; indirilmiş eski aylar atlanır.

        Hata veren ay dosya bırakmaz, sonraki geri doldurma yalnızca onu yeniden ister. KAP art arda
        kapatırsa çalıştırma biter (raporlardaki kural, ADR-028): kapalıyken ay ay ısrar etmek hem
        yük bindirir hem de sıradaki ayları hiç istenmeden bitirir."""
        failures = 0
        for month in reversed(list(month_starts(ctx.start, ctx.end))):
            key = f"month={month:%Y-%m}"
            month_end = min(
                ctx.end,
                date(month.year + (month.month == 12), month.month % 12 + 1, 1) - timedelta(days=1),
            )
            # Son bir haftaya değen ay her çalıştırmada baştan çekilir (dosya tüm ayı içerir)
            recent = month_end >= ctx.end - timedelta(days=7)
            if not recent and ctx.should_skip(key):
                continue
            try:
                yield Batch(load(month, month_end), key)
                failures = 0
            except Exception as exc:
                yield Batch(None, key, error=f"{type(exc).__name__}: {exc}")
                failures += 1
                if failures >= MAX_CONSECUTIVE_FAILURES:
                    log.warning("KAP: %s sonrası durduruldu (%s)", type(exc).__name__, key)
                    return

    def iter_financial_reports(
        self, start: date, end: date, cache: dict | None = None
    ) -> Iterator[dict]:
        """Yeniden eskiye aylık pencerelerle finansal rapor bildirimleri (fonlar hariç).

        cache: aynı çalıştırmada bir pencere iki kez istenirse (kapsam turu + geçmiş turu) KAP'a
        ikinci arama gitmez."""
        window_end = end
        while window_end >= start:
            window_start = max(start, window_end - timedelta(days=WINDOW_DAYS - 1))
            span = (window_start, window_end)
            if cache is not None and span in cache:
                items = cache[span]
            else:
                items = [
                    d
                    for d in self._search(window_start, window_end)
                    if d.get("stockCodes") and not d.get("fundCode")
                ]
                items.sort(key=lambda d: d.get("disclosureIndex", 0), reverse=True)
                if cache is not None:
                    cache[span] = items
            yield from items
            window_end = window_start - timedelta(days=1)

    def _report_order(self, ctx: FetchContext, cache: dict) -> Iterator[dict]:
        """Önce kapsam: son COVERAGE_DAYS içinde her şirketin en yeni raporu (tarama yalnızca
        şirketin son raporunu kullanır). Sonra geçmiş, eskisi gibi yeniden eskiye. Böylece
        gecelik sınır ya da KAP'ın erken kesmesi şirket sayısını değil geçmişin derinliğini
        kısaltır."""
        seen: set[str] = set()
        recent_start = max(ctx.start, ctx.end - timedelta(days=COVERAGE_DAYS))
        for meta in self.iter_financial_reports(recent_start, ctx.end, cache):
            code = str(meta["stockCodes"]).split(",")[0].strip()
            if code and code not in seen:
                seen.add(code)
                yield meta
        yield from self.iter_financial_reports(ctx.start, ctx.end, cache)

    def _fetch_financial_reports(self, ctx: FetchContext) -> Iterator[Batch]:
        # Pencereler sırayla listelenir; sınır dolunca daha eski pencereler istenmez
        fetched = 0
        done: set[str] = set()
        failures = 0
        for meta in self._report_order(ctx, {}):
            key = f"disclosure={meta['disclosureIndex']}"
            if key in done or ctx.should_skip(key):
                continue
            if fetched >= self.settings.kap_max_reports:
                log.info("KAP: çalıştırma sınırına ulaşıldı (%d)", fetched)
                break
            fetched += 1
            done.add(key)
            try:
                resp = self.http.get(DISCLOSURE_URL.format(index=meta["disclosureIndex"]))
                yield Batch(parse_report_html(resp.text, meta), key)
                failures = 0
            except Exception as exc:
                yield Batch(None, key, error=f"{type(exc).__name__}: {exc}")
                failures += 1
                status = getattr(getattr(exc, "response", None), "status_code", None)
                # KAP yükü sözleşmeli API'ye yönlendirmek istiyor (ADR-028): hız sınırı ya da
                # erişim reddi gelirse, ya da bağlantı art arda koparsa o çalıştırma biter;
                # indirilemeyen raporlar dosyası olmadığı için sonraki çalıştırmada yeniden denenir
                if status in (403, 429) or failures >= MAX_CONSECUTIVE_FAILURES:
                    log.warning(
                        "KAP: %s sonrası durduruldu (%d rapor)", type(exc).__name__, fetched
                    )
                    break
