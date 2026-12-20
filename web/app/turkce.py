"""Sayıların ardına gelen Türkçe ek: "%47'si", "%26'sı", "%40'ı", "2'si" (okunuşa göre)."""

from __future__ import annotations

import re

# Sayının okunuşundaki son kelimeye göre iyelik eki (3. tekil kişi)
_BIRLER = {1: "i", 2: "si", 3: "ü", 4: "ü", 5: "i", 6: "sı", 7: "si", 8: "i", 9: "u"}
_ONLAR = {1: "u", 2: "si", 3: "u", 4: "ı", 5: "si", 6: "ı", 7: "i", 8: "i", 9: "ı"}


def _iyelik(n: int) -> str:
    if n == 0:
        return "ı"  # sıfır
    if n % 10:
        return _BIRLER[n % 10]
    if n % 100:
        return _ONLAR[n % 100 // 10]
    if n % 1000:
        return "ü"  # yüz
    return "i"  # bin


def ek(text: object, belirtme: bool = False) -> str:
    """Biçimlenmiş sayıya kesme işaretiyle iyelik eki ekler; belirtme=True: "'sini", "'ünü".

    Ondalıklı sayıda ek virgülden sonraki kısmın okunuşuna göre gelir ("%57,7'si").
    """
    s = str(text)
    digits = re.sub(r"[^\d,]", "", s)
    if not digits.strip(","):
        return s
    part = digits.rsplit(",", 1)[-1] if "," in digits else digits
    suffix = _iyelik(int(part or 0))
    if belirtme:
        suffix += "n" + suffix[-1]
    return f"{s}'{suffix}"
