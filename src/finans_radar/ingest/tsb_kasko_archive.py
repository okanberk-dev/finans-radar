"""TSB kasko değer listesi Excel arşivini indirir.

Türkiye Sigorta Birliği toplu Excel paylaşımını 1 Ocak 2027'de durduruyor. Bu modül,
https://www.tsb.org.tr/tr/kasko-deger-listesi sayfasının kendi kullandığı açık uç
noktalardan arşiv bağlantılarını alır ve dosyaları yavaş tempoda indirir.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Protocol

import httpx

BASE_URL = "https://www.tsb.org.tr"
PAGE_URL = f"{BASE_URL}/tr/kasko-deger-listesi"
MONTH_LIST_PATH = "/InsuranceData/GetMonthList"
ARCHIVE_LINK_PATH = "/InsuranceData/GetInsuranceDataArchiveFile"
XLSX_MAGIC = b"PK"  # .xlsx bir zip arşividir
DEFAULT_USER_AGENT = "finans-radar/0.1 (kisisel, ticari olmayan arsivleme; dusuk hizli)"
DEFAULT_VOLUME_DIR = "/Volumes/finans/bronze/manual/tsb_kasko"
DEFAULT_LOCAL_DIR = "data/manual/tsb_kasko"
EARLIEST_YEAR = 2000  # alt sınır; gezinti zaten ilk boş yılda durur


@dataclass(frozen=True)
class ArchiveFile:
    year: int
    month: int
    path: str

    @property
    def filename(self) -> str:
        return self.path.rsplit("/", 1)[-1]

    @property
    def url(self) -> str:
        return f"{BASE_URL}{self.path}"


class AccessBlockedError(RuntimeError):
    """Site isteği reddetti ya da beklenen içerik yerine başka bir şey döndü.

    Bot korumasını aşmaya çalışmayız: bu hata çalışmayı durdurur.
    """


class TsbKaskoClient:
    """Sayfanın uç noktalarına sıralı ve aralıklı istek atan ince istemci."""

    def __init__(
        self,
        http: httpx.Client,
        *,
        user_agent: str,
        delay_seconds: float = 5.0,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._http = http
        self._headers = {"User-Agent": user_agent, "Referer": PAGE_URL}
        self._delay = delay_seconds
        self._sleep = sleep
        self._requested = False
        self._month_ids: dict[int, int] | None = None

    def _get(self, path: str, params: dict[str, str] | None = None) -> httpx.Response:
        if self._requested:
            self._sleep(self._delay)
        self._requested = True
        response = self._http.get(f"{BASE_URL}{path}", params=params, headers=self._headers)
        if response.status_code != 200:
            raise AccessBlockedError(f"{path}: HTTP {response.status_code}")
        return response

    def _get_json(self, path: str, params: dict[str, str] | None = None) -> object:
        response = self._get(path, params)
        if "json" not in response.headers.get("Content-Type", ""):
            raise AccessBlockedError(f"{path}: JSON yerine başka içerik döndü")
        return response.json()

    def month_ids(self) -> dict[int, int]:
        """Ay sırası (1-12) -> sitenin kendi ay Id'si."""
        if self._month_ids is None:
            months = self._get_json(MONTH_LIST_PATH)
            self._month_ids = {m["MonthOrder"]: m["Id"] for m in months}
        return self._month_ids

    def archive_file(self, year: int, month: int) -> ArchiveFile | None:
        month_id = self.month_ids()[month]
        path = self._get_json(ARCHIVE_LINK_PATH, {"Year": str(year), "MonthId": str(month_id)})
        if not path:  # o ay için yayımlanmış liste yoksa site `null` döndürür
            return None
        return ArchiveFile(year=year, month=month, path=str(path))

    def fetch(self, file: ArchiveFile) -> bytes:
        data = self._get(file.path).content
        if not data.startswith(XLSX_MAGIC):
            raise AccessBlockedError(f"{file.path}: Excel dosyası yerine başka içerik döndü")
        return data


class Target(Protocol):
    """İndirilen dosyaların yazıldığı yer (yerel klasör ya da UC volume)."""

    def exists(self, name: str) -> bool: ...

    def write(self, name: str, data: bytes) -> None: ...


class LocalTarget:
    def __init__(self, directory: Path) -> None:
        self._dir = Path(directory)

    def exists(self, name: str) -> bool:
        return (self._dir / name).is_file()

    def write(self, name: str, data: bytes) -> None:
        path = self._dir / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)


class VolumeTarget:
    """Unity Catalog volume'u; `files` bir databricks-sdk `WorkspaceClient().files` nesnesidir."""

    def __init__(self, files, volume_dir: str) -> None:
        self._files = files
        self._dir = volume_dir.rstrip("/")
        self._created: set[str] = set()

    def exists(self, name: str) -> bool:
        from databricks.sdk.errors import NotFound

        try:
            self._files.get_metadata(f"{self._dir}/{name}")
        except NotFound:
            return False
        return True

    def write(self, name: str, data: bytes) -> None:
        path = f"{self._dir}/{name}"
        directory = path.rsplit("/", 1)[0]
        if directory not in self._created:
            self._files.create_directory(directory)
            self._created.add(directory)
        self._files.upload(path, io.BytesIO(data), overwrite=False)


@dataclass
class Report:
    downloaded: list[ArchiveFile] = field(default_factory=list)
    skipped: list[ArchiveFile] = field(default_factory=list)
    missing: list[tuple[int, int]] = field(default_factory=list)
    pending: list[tuple[int, int]] = field(default_factory=list)
    blocked: bool = False
    block_reason: str = ""


def _utc_now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _walk(
    client: TsbKaskoClient,
    periods: Iterable[tuple[int, int]],
    report: Report,
    handle: Callable[[ArchiveFile], None],
) -> None:
    """Dönemleri sırayla gezer; engellenince ya da hiç listesi olmayan bir yıl bitince durur.

    Dönemler en yeniden eskiye verilir. İlk yıl hariç, tamamı boş çıkan bir yıl arşivin
    başlangıcından geriye düşüldüğünü gösterir; daha eski yıllar sorulmaz.
    """
    todo = list(periods)
    first_year = todo[0][0] if todo else None
    found_in_year = 0
    for index, (year, month) in enumerate(todo):
        if index > 0 and year != todo[index - 1][0]:
            if found_in_year == 0 and todo[index - 1][0] != first_year:
                break
            found_in_year = 0
        try:
            file = client.archive_file(year, month)
            if file is None:
                report.missing.append((year, month))
                continue
            found_in_year += 1
            handle(file)
        except AccessBlockedError as exc:
            report.blocked = True
            report.block_reason = str(exc)
            report.pending = todo[index:]
            break


def archive(
    client: TsbKaskoClient,
    target: Target,
    periods: Iterable[tuple[int, int]],
    *,
    now: Callable[[], str] = _utc_now,
) -> Report:
    """Verilen (yıl, ay) dönemlerinin dosyalarını hedefe indirir; var olanı atlar."""
    report = Report()

    def save(file: ArchiveFile) -> None:
        if target.exists(file.filename):
            report.skipped.append(file)
            return
        data = client.fetch(file)
        target.write(file.filename, data)
        meta = {
            "year": file.year,
            "month": file.month,
            "filename": file.filename,
            "source_url": file.url,
            "bytes": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            "downloaded_at": now(),
        }
        meta_name = f"_meta/{file.filename.rsplit('.', 1)[0]}.json"
        target.write(meta_name, json.dumps(meta, ensure_ascii=False, indent=2).encode("utf-8"))
        report.downloaded.append(file)

    _walk(client, periods, report, save)
    return report


def periods_until(today: date, from_year: int) -> list[tuple[int, int]]:
    """`from_year` Ocak'tan bugünün ayına kadar olan dönemler, en yeniden eskiye."""
    periods = [
        (year, month)
        for year in range(from_year, today.year + 1)
        for month in range(1, 13)
        if (year, month) <= (today.year, today.month)
    ]
    return sorted(periods, reverse=True)


def list_links(client: TsbKaskoClient, periods: Iterable[tuple[int, int]]) -> Report:
    """Dosya indirmeden yalnızca arşiv bağlantılarını toplar (`skipped` alanında döner)."""
    report = Report()
    _walk(client, periods, report, report.skipped.append)
    return report


def _build_target(args: argparse.Namespace) -> Target:
    if args.target == "volume":
        from databricks.sdk import WorkspaceClient

        return VolumeTarget(WorkspaceClient().files, args.volume_dir)
    return LocalTarget(Path(args.out))


def main(argv: list[str] | None = None, *, today: date | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="tsb-kasko-archive",
        description="TSB kasko değer listesi Excel arşivini indirir (1 Ocak 2027'den önce).",
    )
    parser.add_argument("--target", choices=["local", "volume"], default="local")
    parser.add_argument("--out", default=DEFAULT_LOCAL_DIR, help="yerel hedef klasör")
    parser.add_argument("--volume-dir", default=DEFAULT_VOLUME_DIR, help="UC volume klasörü")
    parser.add_argument(
        "--from-year",
        type=int,
        default=EARLIEST_YEAR,
        help="en eski yıl; varsayılan: hiç listesi olmayan bir yıla kadar geriye git",
    )
    parser.add_argument("--delay", type=float, default=5.0, help="istekler arası saniye")
    parser.add_argument("--user-agent", default=DEFAULT_USER_AGENT)
    parser.add_argument("--list-only", action="store_true", help="indirme, bağlantıları yaz")
    args = parser.parse_args(argv)

    today = today or date.today()
    periods = periods_until(today, args.from_year)

    with httpx.Client(timeout=120.0, follow_redirects=False) as http:
        client = TsbKaskoClient(http, user_agent=args.user_agent, delay_seconds=args.delay)
        if args.list_only:
            report = list_links(client, periods)
            for file in report.skipped:
                print(f"{file.year}-{file.month:02d}  {file.url}")
        else:
            report = archive(client, _build_target(args), periods)
            print(
                f"{len(report.downloaded)} dosya indirildi, "
                f"{len(report.skipped)} dosya zaten vardı."
            )

    if report.blocked:
        print(f"DURDU: {report.block_reason}")
        print("Site isteği reddetti; koruma aşılmaya çalışılmadı.")
        print("Kalan dönemler elle indirilebilir:")
        print(f"  {PAGE_URL}  (Kasko Değer Listesi Arşivi > Yıl / Ay)")
        blocked_year = report.pending[0][0]
        for year, month in report.pending:
            if year == blocked_year:
                print(f"  {year}-{month:02d}")
        print(f"  ... ve {blocked_year} öncesindeki yıllar (henüz sorulmadı)")
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
