"""'Ya alsaydım?' hesap çekirdeği: eğriler, nakit akışları, üç bazda sonuç, kayan dönemler."""

from __future__ import annotations

from datetime import date, timedelta

import pytest
from app import whatif
from app.whatif import Curve, Flow


def daily_curve(start: date, days: int, rate: float, v0: float = 100.0) -> Curve:
    """Yılda ``rate`` bileşik büyüyen, her takvim günü gözlemi olan eğri."""
    return Curve(
        (start + timedelta(days=i), v0 * (1 + rate) ** (i / 365.25)) for i in range(days + 1)
    )


def test_add_months_clamps_to_month_end():
    assert whatif.add_months(date(2024, 1, 31), 1) == date(2024, 2, 29)
    assert whatif.add_months(date(2023, 12, 15), 2) == date(2024, 2, 15)
    assert whatif.add_years(date(2024, 2, 29), -1) == date(2023, 2, 28)


def test_curve_is_as_of_without_lookahead():
    c = Curve([(date(2024, 1, 2), 10.0), (date(2024, 1, 5), 12.0), (date(2024, 1, 8), 9.0)])
    assert c.at(date(2024, 1, 1)) is None  # seri başlamadan önce değer yok
    assert c.at(date(2024, 1, 4)) == 10.0  # hafta içi boş gün: son bilinen kapanış
    assert c.at(date(2024, 1, 5)) == 12.0
    assert c.at(date(2025, 1, 1)) == 9.0


def test_trade_executes_on_next_session():
    c = Curve([(date(2024, 1, 5), 12.0), (date(2024, 1, 8), 9.0)])
    # Cumartesi verilen emir pazartesi fiyatından gerçekleşir, cuma fiyatından değil
    assert c.trade(date(2024, 1, 6)) == (date(2024, 1, 8), 9.0)
    assert c.trade(date(2024, 1, 1)) is None
    assert c.trade(date(2024, 2, 1)) == (date(2024, 1, 8), 9.0)


def test_monthly_curve_interpolates_geometrically():
    c = Curve([(date(2024, 1, 31), 100.0), (date(2024, 3, 1), 400.0)], interpolate=True)
    assert c.at(date(2024, 2, 15)) == pytest.approx(200.0)
    assert c.trade(date(2024, 2, 15)) == (date(2024, 2, 15), pytest.approx(200.0))


def test_curve_drops_invalid_points():
    c = Curve([(date(2024, 1, 1), 0.0), (date(2024, 1, 2), None), (date(2024, 1, 3), 5.0)])
    assert c.dates == [date(2024, 1, 3)]


def test_plan_lump_sum_and_monthly():
    cpi = Curve([(date(2020, 1, 1), 100.0), (date(2021, 1, 1), 200.0)])
    assert whatif.plan("tek", date(2020, 3, 1), date(2021, 3, 1), 500) == [
        Flow(date(2020, 3, 1), 500)
    ]
    fixed = whatif.plan("aylik", date(2020, 3, 15), date(2020, 6, 15), 1000, cpi, indexed=False)
    # Bitiş günündeki taksit alınmaz (yatırımda kalacak süresi yok)
    assert [f.day for f in fixed] == [date(2020, 3, 15), date(2020, 4, 15), date(2020, 5, 15)]
    assert {f.amount for f in fixed} == {1000}
    indexed = whatif.plan("aylik", date(2020, 12, 15), date(2021, 2, 15), 1000, cpi)
    # Bugünün 1.000 TL'si, fiyatlar yarı düzeydeyken 500 TL'dir
    assert [round(f.amount) for f in indexed] == [500, 1000]


def test_xirr_matches_compound_growth():
    assert whatif.xirr([(date(2020, 1, 1), -100.0), (date(2022, 1, 1), 121.0)]) == pytest.approx(
        0.10, abs=1e-3
    )
    # Düzenli alım: her taksit yılda %20 büyüyen varlığa girerse para ağırlıklı getiri %20'dir
    curve = daily_curve(date(2018, 1, 1), 3000, 0.20)
    flows = whatif.plan("aylik", date(2018, 1, 1), date(2024, 1, 1), 100, None, indexed=False)
    units = sum(f.amount / curve.at(f.day) for f in flows)
    final = units * curve.at(date(2024, 1, 1))
    rate = whatif.xirr([*[(f.day, -f.amount) for f in flows], (date(2024, 1, 1), final)])
    assert rate == pytest.approx(0.20, abs=1e-4)


def test_xirr_needs_both_signs_and_time():
    assert whatif.xirr([(date(2020, 1, 1), -100.0)]) is None
    assert whatif.xirr([(date(2020, 1, 1), -100.0), (date(2020, 1, 10), 101.0)]) is None
    assert whatif.xirr([(date(2020, 1, 1), 100.0), (date(2022, 1, 1), 120.0)]) is None


def test_outcome_three_lenses():
    start, end = date(2020, 1, 1), date(2022, 1, 1)
    asset = Curve([(start, 10.0), (end, 30.0)])  # 3 katı
    cpi = Curve([(date(2020, 1, 1), 100.0), (date(2022, 1, 1), 200.0)])  # fiyatlar 2 katı
    usd = Curve([(start, 5.0), (end, 7.5)])  # dolar 1,5 katı
    flows = [Flow(start, 1000.0)]
    sc = whatif.build(flows, [start, end], cpi, usd)
    res = whatif.outcome(whatif.simulate(asset, flows, [start, end]), sc)
    assert res["final"] == pytest.approx(3000)
    assert res["nominal"] == pytest.approx(2.0)
    assert res["real"] == pytest.approx(0.5)  # 3 / 2 - 1
    assert res["usd"] == pytest.approx(1.0)  # 3 / 1,5 - 1
    assert res["invested_real"] == pytest.approx(2000)  # 1.000 TL bugünün parasıyla
    assert res["invested_usd"] == pytest.approx(200)
    assert res["final_usd"] == pytest.approx(400)
    assert res["nominal_ann"] == pytest.approx(3**0.5 - 1, abs=1e-3)
    assert res["real_ann"] == pytest.approx(1.5**0.5 - 1, abs=1e-3)
    assert res["usd_ann"] == pytest.approx(2**0.5 - 1, abs=1e-3)


def test_short_scenarios_are_not_annualised():
    start, end = date(2024, 1, 1), date(2024, 7, 1)
    asset = Curve([(start, 10.0), (end, 12.0)])
    cpi = Curve([(start, 100.0), (end, 110.0)])
    sc = whatif.build([Flow(start, 100.0)], [start, end], cpi, None)
    res = whatif.outcome(whatif.simulate(asset, sc.flows, sc.grid), sc)
    assert res["nominal"] == pytest.approx(0.2)
    assert res["nominal_ann"] is None and res["real_ann"] is None
    assert res["usd"] is None and res["final_usd"] is None


def test_asset_that_did_not_exist_is_not_compared():
    late = Curve([(date(2021, 1, 4), 10.0), (date(2022, 1, 3), 20.0)])
    flows = [Flow(date(2020, 1, 1), 100.0)]
    grid = [date(2020, 1, 1), date(2022, 1, 3)]
    assert whatif.simulate(late, flows, grid) == [None, None]
    cpi = Curve([(date(2020, 1, 1), 100.0)])
    sc = whatif.build(flows, grid, cpi, None)
    assert whatif.outcome(whatif.simulate(late, flows, grid), sc) is None


def test_simulate_ignores_prices_after_grid_day():
    """Bir günün portföy değeri yalnızca o güne kadarki fiyatlara bağlıdır."""
    d = [date(2024, 1, 2) + timedelta(days=i) for i in range(6)]
    a = Curve(zip(d, [10, 11, 12, 13, 14, 15], strict=True))
    b = Curve(zip(d, [10, 11, 12, 99, 1, 500], strict=True))
    flows = [Flow(d[0], 100.0), Flow(d[2], 100.0)]
    assert whatif.simulate(a, flows, d[:3]) == whatif.simulate(b, flows, d[:3])


def test_journey_tracks_real_drawdown_and_time_underwater():
    days = [date(2024, 1, 1) + timedelta(days=i) for i in range(5)]
    asset = Curve(zip(days, [10, 8, 6, 9, 12], strict=True))
    cpi = Curve([(date(2024, 1, 1), 100.0)])  # enflasyon yok: reel = nominal
    flows = [Flow(days[0], 100.0)]
    sc = whatif.build(flows, days, cpi, None)
    trip = whatif.journey(whatif.simulate(asset, flows, days), sc)
    assert trip["worst_date"] == days[2] and trip["worst_real"] == pytest.approx(-0.4)
    assert trip["best_date"] == days[4] and trip["best_real"] == pytest.approx(0.2)
    assert trip["underwater_share"] == pytest.approx(3 / 5)
    assert (trip["underwater_from"], trip["underwater_to"]) == (days[1], days[4])
    assert trip["underwater_now"] is False


def test_rolling_windows_on_steady_growth():
    start = date(2010, 1, 1)
    asset = daily_curve(start, 365 * 12, 0.30)
    cpi = Curve((whatif.add_months(start, i), 100 * 1.10 ** (i / 12)) for i in range(12 * 12 + 1))
    usd = daily_curve(start, 365 * 12, 0.40, v0=2.0)
    out = whatif.rolling(asset, cpi, usd, horizons=(1, 5, 20))
    assert [r["years"] for r in out] == [1, 5]  # 20 yıllık pencere sığmaz
    one = out[0]
    assert one["n"] >= 120
    assert one["beat_inflation"] == 1.0  # %30 > %10
    assert one["beat_usd"] == 0.0  # dolar %40 arttı
    assert one["median"] == pytest.approx(1.30 / 1.10 - 1, abs=5e-3)
    assert one["median_nominal"] == pytest.approx(0.30, abs=2e-3)
    assert one["worst"] <= one["p10"] <= one["median"] <= one["p90"] <= one["best"]
    assert len(one["series"]) == one["n"]


def test_rolling_needs_enough_windows():
    asset = daily_curve(date(2024, 1, 1), 400, 0.3)
    cpi = Curve([(date(2024, 1, 1), 100.0)])
    assert whatif.rolling(asset, cpi, None) == []


def test_lookback_rows_and_alternatives():
    start = date(2015, 1, 1)
    asset = daily_curve(start, 365 * 6, 0.50)
    usd = daily_curve(start, 365 * 6, 0.20, v0=3.0)
    cpi = Curve((whatif.add_months(start, i), 100 * 1.15 ** (i / 12)) for i in range(73))
    rows = whatif.lookback(asset, cpi, usd, {"usd": usd}, amount=10_000)
    assert [r["label"] for r in rows] == [
        "1 yıl önce",
        "3 yıl önce",
        "5 yıl önce",
        "İlk işlem günü",
    ]
    one = rows[0]
    assert one["final"] == pytest.approx(15_000, rel=2e-3)
    assert one["alts"]["usd"] == pytest.approx(12_000, rel=2e-3)
    assert one["usd"] == pytest.approx(1.5 / 1.2 - 1, abs=2e-3)
    assert rows[1]["nominal_ann"] == pytest.approx(0.50, abs=2e-3)


def test_thin_keeps_endpoints():
    idx = whatif.thin(5000, 100)
    assert idx[0] == 0 and idx[-1] == 4999 and len(idx) <= 101
    assert whatif.thin(10, 100) == list(range(10))


def test_exactly_one_calendar_year_is_annualised():
    # 365 gün / 365,25 < 1 olsa da 18.12.2025 → 18.12.2026 tam bir yıldır
    start, end = date(2025, 12, 18), date(2026, 12, 18)
    asset = Curve([(start, 10.0), (end, 15.0)])
    cpi = Curve([(date(2025, 12, 1), 100.0), (date(2026, 12, 1), 125.0)])
    sc = whatif.build([Flow(start, 100.0)], [start, end], cpi, None)
    res = whatif.outcome(whatif.simulate(asset, sc.flows, sc.grid), sc)
    assert res["nominal_ann"] == pytest.approx(0.5, abs=2e-3)
    assert res["real_ann"] == pytest.approx(0.2, abs=2e-3)
    # Bir gün eksiği yıllıklandırılmaz
    short = whatif.build([Flow(start, 100.0)], [start, end - timedelta(days=1)], cpi, None)
    assert whatif.summary(150.0, short)["nominal_ann"] is None


def test_installment_waiting_for_a_session_counts_as_cash():
    # Cumartesi yatırılan taksit pazartesi gerçekleşir; senaryo pazar biterse para nakittedir
    fri, sat, sun, mon = (date(2024, 7, 5) + timedelta(days=i) for i in range(4))
    asset = Curve([(date(2024, 6, 3), 10.0), (fri, 20.0), (mon, 20.0)])
    flows = [Flow(date(2024, 6, 3), 1000.0), Flow(sat, 1000.0)]
    values = whatif.simulate(asset, flows, [date(2024, 6, 3), fri, sat, sun, mon])
    assert values[1] == pytest.approx(2000.0)  # 100 pay × 20
    assert values[2] == pytest.approx(3000.0)  # ikinci taksit emirde, nakit olarak bekliyor
    assert values[3] == pytest.approx(3000.0)
    assert values[4] == pytest.approx(3000.0)  # pazartesi 50 pay daha alındı
    cpi = Curve([(date(2024, 6, 1), 100.0)])
    sc = whatif.build(flows, [date(2024, 6, 3), sun], cpi, None)
    res = whatif.outcome(whatif.simulate(asset, flows, sc.grid), sc)
    assert res["invested"] == pytest.approx(2000.0)
    assert res["nominal"] == pytest.approx(0.5)  # yatırılan 2.000, değer 3.000


def test_first_installment_waiting_is_worth_its_cash():
    sat, mon = date(2024, 1, 6), date(2024, 1, 8)
    asset = Curve([(date(2024, 1, 5), 12.0), (mon, 10.0)])
    assert whatif.simulate(asset, [Flow(sat, 500.0)], [sat, mon]) == [500.0, 500.0]


def test_xirr_survives_very_long_periods():
    # 60 yıl: -%100'e yakın oranlarda iskonto çarpanı taşar; hata vermemeli
    rate = whatif.xirr([(date(1962, 1, 2), -100.0), (date(2022, 1, 2), 100.0 * 1.08**60)])
    assert rate == pytest.approx(0.08, abs=1e-3)
