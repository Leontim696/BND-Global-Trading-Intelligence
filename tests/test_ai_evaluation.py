"""Evaluarea fiecărui AI: MAE/MFE, degradare, cost pe vot corect, roluri, vetouri, oportunități respinse."""

import sqlite3
from datetime import date, datetime, timedelta, timezone

from src.bnd import ai_evaluation as ev
from src.bnd.council_analytics import _split_ids
from src.bnd.market_data import Candle


def candles(start: date, closes):
    out = []
    for i, c in enumerate(closes):
        d = start + timedelta(days=i)
        out.append(Candle(datetime(d.year, d.month, d.day, tzinfo=timezone.utc), c, c * 1.01, c * 0.98, c, 1))
    return out


def dec(day, votes, outcome, vote="BUY", meta=None, symbol="GOLD"):
    return {"symbol": symbol, "day": day, "horizon": 3, "outcome": outcome, "vote": vote,
            "uncertain": vote == "HOLD", "meta": meta or {},
            "votes": {a: {"initial": (v, 0.6)} for a, v in votes.items()}}


def test_excursions_are_measured_in_the_direction_of_each_vote():
    data = {"GOLD": candles(date(2026, 12, 1), [100, 100, 110, 95, 105])}
    d = {"x": dec("2026-12-02", {"gpt": "BUY", "grok": "SELL", "gemini": "HOLD"}, 0.05)}
    x = ev.excursions(d, data)
    # Intrare 100 (închiderea din 1.12); orizont 2–4.12: maxim 110×1,01, minim 95×0,98.
    assert round(x["gpt"]["mfe_pct"], 2) == 11.1 and round(x["gpt"]["mae_pct"], 2) == -6.9
    assert round(x["grok"]["mfe_pct"], 2) == 6.9 and round(x["grok"]["mae_pct"], 2) == -11.1
    assert "gemini" not in x


def test_degradation_flags_a_clear_drop_with_enough_calls():
    d = {}
    for i in range(24):
        day = (date(2026, 12, 1) + timedelta(days=i)).isoformat()
        right = i < 12 or i % 4 == 0
        d[f"{day}:A"] = dec(day, {"gpt": "BUY", "grok": "BUY"}, 0.01 if right else -0.01)
    g = ev.degradation(d)
    assert g["gpt"]["first_half"] == 1.0 and g["gpt"]["degrading"]
    assert len(g["gpt"]["weeks"]) >= 4


def test_cost_per_correct_vote_uses_the_billed_cost_of_each_agent():
    trace = {"trace": {"agents": {"gpt": {"cost_usd": "0.02"}, "gemini": {"cost_usd": "0.01"}}}}
    d = {"a": dec("2026-12-01", {"gpt": "BUY", "gemini": "SELL"}, 0.02, meta=trace),
         "b": dec("2026-12-02", {"gpt": "BUY", "gemini": "BUY"}, 0.02, meta=trace)}
    c = ev.cost_per_hit(d)
    assert c["gpt"]["hits"] == 2 and round(c["gpt"]["cost_per_hit"], 3) == 0.02
    assert c["gemini"]["hits"] == 1 and round(c["gemini"]["cost_per_hit"], 3) == 0.02


def test_roles_vetoes_and_rejected_opportunities():
    roles = {"deepseek": "primul filtru", "gpt": "neîntrebat", "claude": "verificarea riscului"}
    d = {"a": dec("2026-12-01", {}, -0.03, vote="HOLD",
                  meta={"roles": roles, "review": "blocat", "net_before_review": 2, "bot_signal": 1}),
         "b": dec("2026-12-02", {}, 0.04, vote="HOLD", meta={"roles": roles, "bot_signal": 1})}
    assert ev.roles(d)["gpt"] == {"asked": 0, "skipped": 2, "roles": {}}
    assert ev.vetoes(d) == {"count": 1, "saved": 1, "cost": 0, "blocked_mean_pct": -3.0}
    r = ev.rejected(d)
    assert r["count"] == 2 and r["would_win"] == 1 and round(r["mean_pct"], 2) == 0.5
    text = ev.render(ev.evaluate(d, {}))
    assert "Vetourile lui Claude" in text and "Oportunitățile respinse" in text


def test_decisions_settled_across_a_stock_split_are_left_out_but_crypto_crashes_are_not():
    db = sqlite3.connect(":memory:")
    db.execute("CREATE TABLE decisions (id TEXT, symbol TEXT, outcome_return REAL)")
    db.executemany("INSERT INTO decisions VALUES (?, ?, ?)", [
        ("2026-11-03:ITA", "ITA", -0.666), ("2026-11-06:ITA", "ITA", 0.05),
        ("2026-11-03:PEPE", "PEPE", -0.67), ("2026-11-03:GOLD", "GOLD", None)])
    assert _split_ids(db) == {"2026-11-03:ITA"}
