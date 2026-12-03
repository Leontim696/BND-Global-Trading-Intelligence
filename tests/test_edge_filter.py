"""Filtrul de avantaj insuficient: intrări noi doar când istoricul semnalului acoperă costurile."""

import json
from datetime import datetime, timedelta, timezone

from src.bnd import edge_filter as ef
from src.bnd import paper_runner
from src.bnd.market_data import Candle


def closes_to_candles(closes):
    t0 = datetime(2025, 1, 1, tzinfo=timezone.utc)
    return [Candle(t0 + timedelta(days=i), c, c, c, c, 1) for i, c in enumerate(closes)]


def test_a_steady_trend_followed_long_passes_and_a_noisy_flat_market_does_not():
    trend = closes_to_candles([100 * 1.004 ** i for i in range(300)])
    ok = ef.assess(trend, [1] * 300, cost=0.002)
    assert ok["ok"] and ok["samples"] == 250 and ok["mean"] > 0.019

    noise = closes_to_candles([100 + (1 if i % 2 else -1) for i in range(300)])
    bad = ef.assess(noise, [1] * 300, cost=0.002)
    assert not bad["ok"] and bad["reason"].startswith("avantaj insuficient")


def test_too_few_signals_is_a_reason_to_stay_in_cash_and_shorts_count_symmetrically():
    trend = closes_to_candles([100 * 0.996 ** i for i in range(300)])
    sparse = [0] * 300
    sparse[100] = -1
    few = ef.assess(trend, sparse, cost=0.0)
    assert not few["ok"] and "date insuficiente (1 cazuri" in few["reason"]
    assert ef.assess(trend, [-1] * 300, cost=0.002)["ok"]       # short pe o scădere constantă


def test_only_new_entries_and_flips_are_filtered():
    assert ef.is_new_entry(0.0, 0.1) and ef.is_new_entry(0.1, -0.1)
    assert not ef.is_new_entry(0.1, 0.2) and not ef.is_new_entry(0.1, 0.0)
    assert ef.round_trip_cost(0.05, 0.05, 5.0, 5) == 2 * 0.001 + 0.05 * 5 / 365


def test_the_option_is_stored_with_the_account_and_writes_its_reasons(tmp_path, capsys):
    from tests.test_end_to_end import prepare
    from src.bnd.universe import UNIVERSES
    names = [m.name for m in UNIVERSES["etf"]][:6]
    data_dir = prepare(tmp_path, markets=names, days=400)
    base = ["--state", str(tmp_path / "p.sqlite"), "--data-dir", str(data_dir), "--json", str(tmp_path / "o.json"),
            "--markets", ",".join(names)]
    assert paper_runner.main(base + ["--capital", "10000", "--edge-filter"]) == 0
    capsys.readouterr()
    out = json.loads((tmp_path / "o.json").read_text())
    assert out["settings"]["edge_filter"] is True and "no_trade" in out
    for name, reason in out["no_trade"].items():
        assert out["weights"][name] == 0.0 and ("avantaj" in reason or "date insuficiente" in reason)

    # Rulările următoare păstrează opțiunea salvată la crearea contului.
    assert paper_runner.main(base) == 0
    capsys.readouterr()
    assert "no_trade" in json.loads((tmp_path / "o.json").read_text())
