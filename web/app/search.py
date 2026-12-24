"""Hisse arama: sembol ya da şirket adıyla (ADR-047).

Yazılan ad kayıtlı adla nadiren birebir aynıdır: "coca cola" Coca-Cola'yı, "türk hava" ile
"TURK HAVA" Türk Hava Yolları'nı bulmalı. İki taraf da küçük harfe, Türkçe ve aksanlı harflerin
düz haline indirgenir; boşluk ve noktalama sayılmaz. Listedeki süzgeç de (app.js `fold`) aynı
kuralı kullanır.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from . import db, plain

LETTERS = (*"ABCDEFGHIJKLMNOPQRSTUVWXYZ", "#")  # "#": rakamla başlayan adlar
# Adın sıraya girdiği hali: "The Coca-Cola Company" C harfindedir; adı olmayanda sembol
SORT_NAME = (
    "regexp_replace(lower(strip_accents(coalesce(nullif(trim(name), ''), ticker))), '^the ', '')"
)
LETTER_SQL = (
    f"CASE WHEN {SORT_NAME} SIMILAR TO '[a-z].*' THEN upper(left({SORT_NAME}, 1)) ELSE '#' END"
)


def fold(text: str | None) -> str:
    """Küçük harf, düz Latin harfleri: 'Şişe Cam' -> 'sise cam'."""
    plain_i = (text or "").replace("ı", "i").replace("İ", "i").lower()
    out = unicodedata.normalize("NFKD", plain_i)
    return "".join(c for c in out if not unicodedata.combining(c))


def squash(text: str | None) -> str:
    """Yalnızca harf ve rakam: 'Coca-Cola' -> 'cocacola'."""
    return re.sub(r"[^a-z0-9]+", "", fold(text))


def find(market: str, q: str) -> list[dict[str, Any]]:
    """Aramaya uyan tarama satırları, en yakın eşleşmeden başlayarak.

    `near`: 0 sembolün kendisi, 1-2 adda ayrı bir kelime ("ford" Ford Motor'da kelime, Hartford'da
    parça), büyüdükçe daha uzak. Aynı yakınlıkta kolay alınıp satılan ve büyük şirket önce gelir.
    """
    want, words = squash(q), re.findall(r"[a-z0-9]+", fold(q))
    if not want:
        return []
    whole = re.compile(rf"(?<![a-z0-9]){'[^a-z0-9]*'.join(words)}(?![a-z0-9])")
    hits = []
    for r in plain.rows(market):
        sym, name = squash(r["symbol"]), fold(r.get("name")).removeprefix("the ")
        flat, at = squash(name), whole.search(name)
        if want not in flat and want not in sym:
            continue
        near = (
            0
            if sym == want
            else 1
            if at and at.start() == 0
            else 2
            if at
            else 3
            if flat.startswith(want)
            else 4
            if sym.startswith(want)
            else 5
            if want in flat
            else 6
        )
        size = r["market_cap"] if plain.known(r.get("market_cap")) else 0
        hits.append((near, not r.get("liquid"), -size, r["symbol"], {**r, "near": near}))
    return [h[-1] for h in sorted(hits, key=lambda h: h[:-1])]


def letter_counts(where: str = "", params: list[Any] | None = None) -> list[tuple[str, int]]:
    """ABD taramasında ada göre harfler ve hisse sayıları (`where`: açık süzgeç)."""
    got = {
        r["letter"]: r["n"]
        for r in db.rows(
            f"SELECT {LETTER_SQL} AS letter, count(*) AS n FROM us_screen {where} GROUP BY 1",
            params or [],
        )
    }
    return [(c, got.get(c, 0)) for c in LETTERS]
