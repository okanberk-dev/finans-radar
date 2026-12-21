"""Saf Python istatistik yardımcıları (sitede numpy yok).

Newey-West t istatistiği, Sharpe, en büyük düşüş, Deflated Sharpe (Bailey ve López de Prado
2014) ve PBO / CSCV (Bailey, Borwein, López de Prado ve Zhu 2017).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from itertools import combinations
from statistics import NormalDist

_N = NormalDist()
EULER_GAMMA = 0.5772156649015329


def mean(xs: Sequence[float]) -> float | None:
    return sum(xs) / len(xs) if xs else None


def stdev(xs: Sequence[float]) -> float | None:
    if len(xs) < 2:
        return None
    m = sum(xs) / len(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def moments(xs: Sequence[float]) -> tuple[float, float]:
    """Çarpıklık ve basıklık (normal dağılımda 0 ve 3; fazlalık değil)."""
    n = len(xs)
    if n < 3:
        return 0.0, 3.0
    m = sum(xs) / n
    m2 = sum((x - m) ** 2 for x in xs) / n
    if m2 <= 0:
        return 0.0, 3.0
    m3 = sum((x - m) ** 3 for x in xs) / n
    m4 = sum((x - m) ** 4 for x in xs) / n
    return m3 / m2**1.5, m4 / m2**2


def newey_west_t(xs: Sequence[float], lag: int) -> float | None:
    """Ortalamanın Newey-West (Bartlett ağırlıklı) t istatistiği; örtüşen getiriler için."""
    n = len(xs)
    if n < 3:
        return None
    m = sum(xs) / n
    d = [x - m for x in xs]
    lrv = sum(v * v for v in d) / n
    for k in range(1, min(lag, n - 1) + 1):
        g = sum(d[i] * d[i - k] for i in range(k, n)) / n
        lrv += 2 * (1 - k / (lag + 1)) * g
    if lrv <= 0:
        return None
    return m / math.sqrt(lrv / n)


def p_value(t: float | None) -> float | None:
    """İki yönlü p değeri (normal yaklaşım)."""
    if t is None:
        return None
    return 2 * (1 - _N.cdf(abs(t)))


def sharpe(xs: Sequence[float], periods_per_year: float) -> float | None:
    s = stdev(xs)
    if not s:
        return None
    return sum(xs) / len(xs) / s * math.sqrt(periods_per_year)


def max_drawdown(rets: Sequence[float]) -> float | None:
    if not rets:
        return None
    level = peak = 1.0
    worst = 0.0
    for r in rets:
        level *= 1 + r
        peak = max(peak, level)
        worst = min(worst, level / peak - 1)
    return worst


def expected_max_sharpe(sr_var: float, n_trials: int) -> float:
    """N denemede sıfır gerçek Sharpe altında beklenen en yüksek Sharpe (dönem başına)."""
    if n_trials <= 1 or sr_var <= 0:
        return 0.0
    a = _N.inv_cdf(1 - 1 / n_trials)
    b = _N.inv_cdf(1 - 1 / (n_trials * math.e))
    return math.sqrt(sr_var) * ((1 - EULER_GAMMA) * a + EULER_GAMMA * b)


def probabilistic_sharpe(sr: float, sr0: float, n: int, skew: float, kurt: float) -> float | None:
    """Gözlenen (dönem başına) Sharpe'ın sr0'dan büyük olma olasılığı."""
    if n < 3:
        return None
    den = 1 - skew * sr + (kurt - 1) / 4 * sr * sr
    if den <= 0:
        return None
    return _N.cdf((sr - sr0) * math.sqrt(n - 1) / math.sqrt(den))


def deflated_sharpe(
    xs: Sequence[float], sr_var: float, n_trials: int
) -> tuple[float | None, float | None]:
    """(Deflated Sharpe, eşik Sharpe). xs: dönem başına getiriler; sr_var: denemelerin dönem
    başına Sharpe varyansı; n_trials: denenen yapılandırma sayısı."""
    s = stdev(xs)
    if not s or len(xs) < 3:
        return None, None
    sr = sum(xs) / len(xs) / s
    sr0 = expected_max_sharpe(sr_var, n_trials)
    skew, kurt = moments(xs)
    return probabilistic_sharpe(sr, sr0, len(xs), skew, kurt), sr0


def pbo(matrix: Sequence[Sequence[float]], parts: int = 16) -> float | None:
    """Geçmiş testin aşırı uydurulma olasılığı (CSCV).

    matrix: T satır (aynı günler) × N sütun (stratejiler) dönem getirisi. Satırlar sırayla
    ``parts`` parçaya bölünür; parçaların her yarısı seçim (IS), kalanı sınama (OOS) olur. Her
    bölünmede seçimde en yüksek Sharpe'lı strateji, sınamada stratejiler arasında ortancanın
    altında kalıyorsa (logit ≤ 0) o bölünme aşırı uydurma sayılır.
    """
    t = len(matrix)
    n = len(matrix[0]) if t else 0
    if n < 2 or t < parts * 2:
        return None
    size = t // parts
    blocks = []  # her parça için strateji başına (toplam, kare toplamı, adet)
    for b in range(parts):
        rows = matrix[b * size : (b + 1) * size if b < parts - 1 else t]
        blocks.append(
            [(sum(r[j] for r in rows), sum(r[j] ** 2 for r in rows), len(rows)) for j in range(n)]
        )

    def sharpes(idx: Sequence[int]) -> list[float]:
        out = []
        for j in range(n):
            s = sum(blocks[b][j][0] for b in idx)
            q = sum(blocks[b][j][1] for b in idx)
            c = sum(blocks[b][j][2] for b in idx)
            var = (q - s * s / c) / (c - 1) if c > 1 else 0.0
            out.append(s / c / math.sqrt(var) if var > 0 else 0.0)
        return out

    every = range(parts)
    total = bad = 0
    for ins in combinations(every, parts // 2):
        outs = [b for b in every if b not in ins]
        sr_in, sr_out = sharpes(ins), sharpes(outs)
        best = max(range(n), key=lambda j: sr_in[j])
        rank = 1 + sum(1 for j in range(n) if sr_out[j] < sr_out[best])
        w = rank / (n + 1)
        total += 1
        if math.log(w / (1 - w)) <= 0:
            bad += 1
    return bad / total if total else None
