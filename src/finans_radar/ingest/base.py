"""Connector arayüzü.

Her connector bir kaynağı temsil eder ve bir veya daha fazla veri seti sunar.
`fetch` bir dizi `Batch` üretir; her batch volume'da tek bir Parquet dosyası olur:

    {source}/{dataset}/{batch.key}.parquet

Anahtar deterministiktir (ör. `date=2026-12-17`), bu yüzden aynı gün tekrar
çalıştırmak dosyanın üzerine yazar ve veri çoğalmaz.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import ClassVar, Literal

import pandas as pd

from finans_radar.core.http import HttpClient
from finans_radar.core.settings import Settings

Schedule = Literal["daily", "weekly", "monthly", "manual"]


@dataclass(frozen=True)
class Dataset:
    name: str
    description: str
    schedule: Schedule
    # Varsayılan başlangıç: bugün - lookback_days (artımlı, örtüşen pencere)
    lookback_days: int = 10
    # Tam geçmiş için önerilen başlangıç (backfill)
    backfill_start: date | None = None
    # Çalışmak için gereken ayarlar (ör. "evds_api_key"); yoksa atlanır
    requires: tuple[str, ...] = ()
    # İsteğe bağlı kaynak: anahtarı yoksa toplu zamanlamada (schedule) sessizce atlanır, kayıt
    # yazılmaz ve uyarı verilmez; `run` ile açıkça istenirse eskisi gibi "skipped" olur
    optional: bool = False


@dataclass
class Batch:
    df: pd.DataFrame | None
    key: str
    # Tek bir parçanın hatası: çalıştırma devam eder, hata kayda geçer
    error: str | None = None


@dataclass
class FetchContext:
    start: date
    end: date
    # Bu anahtar daha önce yazıldıysa True (gün bazlı dosyaları tekrar indirmemek için)
    exists: Callable[[str], bool] = field(default=lambda key: False)
    force: bool = False
    # Veri setinde daha önce yazılmış tüm anahtarlar (uzantısız); aylık sembol bütçesi gibi
    # "bu ay neler indirildi" hesapları için
    keys: Callable[[], set[str]] = field(default=lambda: set())

    def should_skip(self, key: str) -> bool:
        return not self.force and self.exists(key)


class Connector(ABC):
    name: ClassVar[str]
    description: ClassVar[str]
    datasets: ClassVar[dict[str, Dataset]]

    def __init__(self, http: HttpClient, settings: Settings) -> None:
        self.http = http
        self.settings = settings

    @abstractmethod
    def fetch(self, dataset: str, ctx: FetchContext) -> Iterator[Batch]:
        """Veri setini indirir ve batch'ler halinde döndürür."""


def business_days(start: date, end: date) -> Iterator[date]:
    day = start
    while day <= end:
        if day.weekday() < 5:
            yield day
        day += timedelta(days=1)


def month_starts(start: date, end: date) -> Iterator[date]:
    current = date(start.year, start.month, 1)
    while current <= end:
        yield current
        current = date(current.year + (current.month == 12), current.month % 12 + 1, 1)
