"""Connector kayıt defteri."""

from __future__ import annotations

from finans_radar.ingest.base import Connector

_REGISTRY: dict[str, type[Connector]] = {}


def register(cls: type[Connector]) -> type[Connector]:
    if cls.name in _REGISTRY:
        raise ValueError(f"Connector zaten kayıtlı: {cls.name}")
    _REGISTRY[cls.name] = cls
    return cls


def all_connectors() -> dict[str, type[Connector]]:
    _load_builtin()
    return dict(sorted(_REGISTRY.items()))


def get_connector(name: str) -> type[Connector]:
    connectors = all_connectors()
    if name not in connectors:
        raise KeyError(f"Bilinmeyen kaynak: {name}. Mevcutlar: {', '.join(connectors)}")
    return connectors[name]


def _load_builtin() -> None:
    # Modülleri içe aktarmak @register dekoratörlerini çalıştırır
    from finans_radar.ingest.connectors import (  # noqa: F401
        bist,
        eodhd,
        evds,
        fred,
        kap,
        massive,
        nasdaqtrader,
        sec,
        tcmb,
        tiingo,
        tsb,
        tuik,
        wikipedia,
    )
