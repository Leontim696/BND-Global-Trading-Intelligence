"""Comparația consiliului cu regula reală (regime_switch): semnal recalculat fără date din viitor."""

from datetime import timedelta

from src.bnd import rule_recheck as rr
from src.bnd.council_context import bot_signal
from src.bnd.market_data import load_csv
from tests.test_multi_market_cli import write_markets


def decision(symbol, day, vote, outcome, sma, through=None):
    meta = {"bot_signal": sma}
    if through:
        meta["trace"] = {"data_through": through}
    return {"symbol": symbol, "vote": vote, "uncertain": vote == "HOLD", "outcome": outcome, "meta": meta,
            "votes": {}, "day": day, "horizon": 5}


def test_the_signal_uses_only_candles_up_to_the_vote_and_keeps_the_sma_one(tmp_path):
    write_markets(tmp_path, ["GOLD"], days=500)
    candles = load_csv(tmp_path / "GOLD.csv")
    vote_day = candles[400].open_time + timedelta(days=1)
    d = {f"{vote_day.date()}:GOLD": decision("GOLD", str(vote_day.date()), "BUY", 0.02, 1)}
    fixed = rr.recheck(d, {"GOLD": candles})
    meta = fixed["decisions"][f"{vote_day.date()}:GOLD"]["meta"]
    assert meta["bot_signal"] == bot_signal(candles[:401])          # nimic de după vot
    assert meta["bot_signal_sma"] == 1 and fixed["missing"] == 0


def test_the_audit_trail_cutoff_wins_and_missing_candles_are_counted(tmp_path):
    write_markets(tmp_path, ["GOLD"], days=500)
    candles = load_csv(tmp_path / "GOLD.csv")
    through = candles[300].open_time.isoformat()
    day = str((candles[400].open_time + timedelta(days=1)).date())
    d = {f"{day}:GOLD": decision("GOLD", day, "SELL", -0.01, -1, through),
         f"{day}:XRP": decision("XRP", day, "SELL", -0.01, -1)}
    fixed = rr.recheck(d, {"GOLD": candles})
    assert fixed["decisions"][f"{day}:GOLD"]["meta"]["bot_signal"] == bot_signal(candles[:301])
    assert fixed["missing"] == 1


def test_report_shows_both_comparisons_side_by_side(tmp_path):
    write_markets(tmp_path, ["GOLD"], days=500)
    candles = load_csv(tmp_path / "GOLD.csv")
    d = {}
    for i in range(300, 330):
        day = str((candles[i].open_time + timedelta(days=1)).date())
        d[f"{day}:GOLD"] = decision("GOLD", day, "BUY" if i % 2 else "HOLD", 0.01 if i % 3 else -0.01, 1)
    result = rr.compare(d, {"GOLD": candles})
    text = rr.render(result)
    assert result["decisions"] == 30 and "regime_switch" in text and "SMA 20/50" in text
    assert "| Doar regula |" in text
