"""Beş alanlı cron ifadeleri (dakika saat ay-günü ay hafta-günü).

Yalnızca çalıştırıcının ihtiyacı kadar: `*`, sayı, aralık (`1-5`), liste (`1,3`) ve adım (`*/15`).
Hafta günü 0-6 (0 = Pazar; 7 de Pazar sayılır). Hem ay günü hem hafta günü kısıtlıysa
klasik cron gibi ikisinden biri tutması yeterlidir.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

_RANGES = {
    "minute": (0, 59),
    "hour": (0, 23),
    "day": (1, 31),
    "month": (1, 12),
    "weekday": (0, 7),
}


def _parse_field(text: str, name: str) -> frozenset[int]:
    low, high = _RANGES[name]
    values: set[int] = set()
    for part in text.split(","):
        part = part.strip()
        if not part:
            raise ValueError(f"Boş cron alanı: {text!r}")
        base, _, step_text = part.partition("/")
        step = int(step_text) if step_text else 1
        if step < 1:
            raise ValueError(f"Geçersiz adım: {part!r}")
        if base == "*":
            start, end = low, high
        elif "-" in base:
            a, b = base.split("-", 1)
            start, end = int(a), int(b)
        else:
            start = int(base)
            end = high if step_text else start
        if not (low <= start <= high and low <= end <= high and start <= end):
            raise ValueError(f"{name} alanı aralık dışı: {part!r}")
        values.update(range(start, end + 1, step))
    if name == "weekday" and 7 in values:
        values.discard(7)
        values.add(0)
    return frozenset(values)


@dataclass(frozen=True)
class Cron:
    expr: str
    minutes: frozenset[int]
    hours: frozenset[int]
    days: frozenset[int]
    months: frozenset[int]
    weekdays: frozenset[int]
    day_restricted: bool
    weekday_restricted: bool

    @classmethod
    def parse(cls, expr: str) -> Cron:
        parts = expr.split()
        if len(parts) != 5:
            raise ValueError(f"Cron ifadesi beş alan olmalı: {expr!r}")
        minute, hour, day, month, weekday = parts
        return cls(
            expr=expr,
            minutes=_parse_field(minute, "minute"),
            hours=_parse_field(hour, "hour"),
            days=_parse_field(day, "day"),
            months=_parse_field(month, "month"),
            weekdays=_parse_field(weekday, "weekday"),
            day_restricted=day != "*",
            weekday_restricted=weekday != "*",
        )

    def matches(self, when: datetime) -> bool:
        if when.minute not in self.minutes or when.hour not in self.hours:
            return False
        if when.month not in self.months:
            return False
        day_ok = when.day in self.days
        # Python: Pazartesi 0; cron: Pazar 0
        weekday_ok = (when.weekday() + 1) % 7 in self.weekdays
        if self.day_restricted and self.weekday_restricted:
            return day_ok or weekday_ok
        return day_ok and weekday_ok

    def previous(self, when: datetime, max_days: int = 40) -> datetime | None:
        """`when` dahil, ondan önceki en son tetiklenme dakikası (yoksa None)."""
        current = when.replace(second=0, microsecond=0)
        limit = current - timedelta(days=max_days)
        while current >= limit:
            if self.matches(current):
                return current
            current -= timedelta(minutes=1)
        return None

    def next(self, when: datetime, max_days: int = 40) -> datetime | None:
        """`when`'den sonraki ilk tetiklenme dakikası (yoksa None)."""
        current = when.replace(second=0, microsecond=0) + timedelta(minutes=1)
        limit = current + timedelta(days=max_days)
        while current <= limit:
            if self.matches(current):
                return current
            current += timedelta(minutes=1)
        return None
