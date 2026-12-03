"""Time Machine și Chart Screener: calcule pe lumânări, reproductibile, fără AI."""

from datetime import datetime, timedelta, timezone

import pytest

from src.bnd import chart_screener as cs
from src.bnd import time_machine as tm
from src.bnd.market_data import Candle


def make(closes, spread=0.01, gap=None):
    t0 = datetime(2024, 1, 1, tzinfo=timezone.utc)
    out = []
    for i, c in enumerate(closes):
        o = gap.get(i, c) if gap else c
        out.append(Candle(t0 + timedelta(days=i), o, max(o, c) * (1 + spread), min(o, c) * (1 - spread), c, 10))
    return out


def wave(n=400, drift=0.0):
    import math
    return [100 * (1 + drift) ** i * (1 + 0.03 * math.sin(i / 3)) for i in range(n)]


def test_results_are_reproducible_and_probabilities_add_up():
    candles = make(wave())
    plan = tm.Plan(side=1, target_pct=3, stop_pct=3, max_days=10)
    a, b = tm.simulate(candles, plan, runs=500), tm.simulate(candles, plan, runs=500)
    assert a == b and a["ok"] and a["seed"] == 7 and a["data_through"].startswith("2025-02-03")
    assert a["p_target"] + a["p_stop"] + a["p_expiry"] == pytest.approx(1.0)
    assert a["distinct_observations"] >= tm.MIN_DISTINCT and a["runs"] == 500
    assert "simulări din" in tm.render("GOLD", a)


def test_a_rising_market_favours_longs_over_shorts_after_costs():
    candles = make(wave(drift=0.004))
    long = tm.simulate(candles, tm.Plan(1, 3, 3, 10), runs=800)
    short = tm.simulate(candles, tm.Plan(-1, 3, 3, 10), runs=800)
    assert long["mean_net_pct"] > short["mean_net_pct"] and long["p_target"] > short["p_target"]


def test_a_gap_through_the_stop_exits_at_the_open_not_at_the_stop():
    bars = [(0.90, 0.91, 0.89, 0.905)]                 # deschide la −10%, stopul e la −3%
    result, days, exit_ = tm._walk(bars, tm.Plan(1, 5, 3, 5))
    assert exit_ == "stop (gap)" and result == pytest.approx(-0.10) and days == 1
    result, _, exit_ = tm._walk(bars, tm.Plan(-1, 5, 3, 5))  # pentru short e câștig peste țintă
    assert exit_ == "țintă" and result == pytest.approx(0.05)


def test_short_history_is_reported_as_insufficient():
    r = tm.simulate(make(wave(60)), tm.Plan(1, 3, 3, 5))
    assert not r["ok"] and "date insuficiente" in r["reason"] and "p_target" not in r


def test_screener_finds_a_breakout_and_a_trend_with_invalidation_and_limits_the_list():
    rising = make([100 + i * 0.2 for i in range(149)] + [140])
    falling = make([200 - i * 0.3 for i in range(150)])
    flat = make([100.0] * 50)
    out = cs.scan({"UP": rising, "DOWN": falling, "NEW": flat}, {"UP": "stock"}, limit=1)
    setups = {(c["market"], c["setup"]) for c in out["candidates"]}
    assert ("UP", "breakout") in setups and ("UP", "trend") in setups and ("DOWN", "trend") in setups
    assert len(out["shortlist"]) == 1 and "istoric scurt" in out["missing"]["NEW"]
    c = next(c for c in out["candidates"] if c["setup"] == "breakout")
    assert c["direction"] == "long" and c["invalidation"].startswith("închidere sub") and c["interval"] == "1d"


def test_mean_reversion_goes_against_the_stretch_and_missing_volume_is_marked():
    closes = [100 + (0.5 if i % 2 else -0.5) for i in range(149)] + [106]
    candles = [Candle(c.open_time, c.open, c.high, c.low, c.close, 0) for c in make(closes)]
    out = cs.scan_market("EURUSD", "forex", candles)
    mr = next(c for c in out if c["setup"] == "revenire la medie")
    assert mr["direction"] == "short" and "fără volum" in mr["notes"][0]


def test_cli_writes_the_shortlist_with_time_machine_estimates(tmp_path, capsys):
    from tests.test_multi_market_cli import write_markets
    write_markets(tmp_path, ["GOLD", "SP500", "BITCOIN"], days=400)
    assert cs.main(["--data-dir", str(tmp_path), "--limit", "2", "--out", str(tmp_path / "s.md")]) == 0
    text = (tmp_path / "s.md").read_text()
    assert text.startswith("# Chart Screener") and "nu deschide poziții" in text
    capsys.readouterr()
