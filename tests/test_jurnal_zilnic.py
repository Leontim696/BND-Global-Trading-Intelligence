"""Jurnalul zilnic: câștigul lui DeepSeek pe fiecare zi, fiecare tranzacție și ce s-a întâmplat."""

import csv
import json
import sqlite3
from datetime import date, datetime, timedelta, timezone

from src.bnd import jurnal_zilnic as jz
from src.bnd.decision_registry import DecisionRegistry
from src.bnd.paper_engine import PaperEngine

START = date(2026, 12, 4)


def _candles(folder, market, closes):
    lines = ["open_time,open,high,low,close,volume"]
    for i, c in enumerate(closes):
        day = (START - timedelta(days=1) + timedelta(days=i)).isoformat()
        lines.append(f"{day}T00:00:00+00:00,{c},{c},{c},{c},1")
    (folder / f"{market}.csv").write_text("\n".join(lines) + "\n")


def _registry(tmp_path, rows):
    """rows: (zi, piață, preț, semnal, meta în plus, votul lui DeepSeek)."""
    reg = DecisionRegistry(tmp_path / "reg.sqlite")
    db = sqlite3.connect(reg.path)
    for day, market, price, signal, meta, vote in rows:
        did = f"{day}:{market}"
        full = {"council_mode": "roluri", "signal": signal, **meta} if signal is not None else meta
        db.execute("INSERT INTO decisions (id, time, symbol, price, horizon_days, vote, rule, uncertain, meta)"
                   " VALUES (?, ?, ?, ?, 5, 'HOLD', 'majority', 0, ?)",
                   (did, day + "T21:40:00+00:00", market, price, json.dumps(full)))
        db.execute("INSERT INTO votes VALUES (?, 'deepseek', 'initial', ?, 0.85)", (did, vote))
    db.commit()
    db.close()
    return reg.path


def test_daily_profit_follows_the_held_position_and_trades_are_documented(tmp_path):
    # Închideri: 3.12 = 100, 4.12 = 100, 5.12 = 110, 6.12 = 99, 7.12 = 99
    _candles(tmp_path, "GOLD", [100, 100, 110, 99, 99])
    reg = _registry(tmp_path, [
        ("2026-12-04", "GOLD", 100, 2.0, {"leverage": 2.0, "reasons": {"deepseek": "trend clar, Fibonacci 61,8%"},
                                          "headlines": ["Aurul urcă"], "news": {"items": 1}}, "BUY"),
        ("2026-12-05", "GOLD", 110, 2.0, {"leverage": 2.0}, "BUY"),           # același semnal: fără tranzacție
        ("2026-12-06", "GOLD", 99, -1.0, {"reasons": {"deepseek": "spargere în jos"}}, "SELL"),
    ])
    end = date(2026, 12, 7)
    decisions = jz.load_decisions(reg, START, end)
    book = jz.deepseek_book(decisions, tmp_path, START, end)
    d = book["daily"]
    assert round(d["2026-12-05"]["pnl"], 2) == 20.0           # 200 $ long × +10%
    assert round(d["2026-12-06"]["pnl"], 2) == -22.0          # 2 unități × (99 − 110)
    assert round(d["2026-12-06"]["cumulative"], 2) == -2.0
    first = book["trades"][0]
    assert (first["market"], first["opened"], first["closed"], first["stake"], first["entry"], first["exit"]) == \
        ("GOLD", "2026-12-04", "2026-12-06", 200.0, 100, 99)
    assert round(first["pnl"], 2) == -2.0 and first["reason"].startswith("trend clar") and first["headlines"]
    second = book["trades"][1]
    assert second["status"] == "deschisă" and second["direction"].startswith("vânzare")
    assert round(sum(t["pnl"] for t in book["trades"]), 6) == round(d["2026-12-07"]["cumulative"], 6)


def test_split_in_registry_prices_does_not_create_fake_profit(tmp_path):
    # Registrul are prețul dinainte de divizarea 3:1 (216), prețurile descărcate sunt ajustate (72).
    _candles(tmp_path, "ITA", [72, 72, 71, 70])
    reg = _registry(tmp_path, [("2026-12-04", "ITA", 216, -1.0, {}, "SELL"),
                               ("2026-12-06", "ITA", 70, 0.0, {}, "HOLD")])
    book = jz.deepseek_book(jz.load_decisions(reg, START, date(2026, 12, 6)), tmp_path, START, date(2026, 12, 6))
    t = book["trades"][0]
    assert t["entry"] == 72 and round(t["pnl_pct"], 2) == round(100 * (1 - 70 / 72), 2)


def test_old_tests_use_deepseeks_own_vote(tmp_path):
    _candles(tmp_path, "SP500", [100, 100, 95])
    reg = _registry(tmp_path, [("2026-12-04", "SP500", 100, None, {}, "SELL")])
    decisions = jz.load_decisions(reg, START, date(2026, 12, 5))
    assert decisions["SP500"]["2026-12-04"]["source"] == "votul lui DeepSeek"
    book = jz.deepseek_book(decisions, tmp_path, START, date(2026, 12, 5))
    assert round(book["daily"]["2026-12-05"]["pnl"], 2) == 5.0


def test_report_shows_every_day_what_happened_and_the_account(tmp_path):
    _candles(tmp_path, "GOLD", [100, 100, 110, 99])
    _candles(tmp_path, "SP500", [50, 50, 50, 50])
    reg = _registry(tmp_path, [
        ("2026-12-04", "GOLD", 100, 1.0, {"roles": {"grok": "știri", "deepseek": "decide"}, "news": {"items": 2}}, "BUY"),
        ("2026-12-04", "SP500", 50, 0.0, {"news": {"blocked_by": ["claude"], "items": 0}}, "BUY"),
    ])
    engine = PaperEngine.create(tmp_path / "paper.sqlite", 10_000, now=datetime(2026, 12, 1, tzinfo=timezone.utc))
    for day, equity in (("2026-12-04", 10_000), ("2026-12-05", 10_050)):
        engine.record("daily_run", {"time": day + "T22:25:00+00:00", "equity": equity},
                      datetime.fromisoformat(day + "T22:25:00+00:00"))
    db = sqlite3.connect(tmp_path / "paper.sqlite")
    db.execute("INSERT INTO fills (client_order_id, symbol, quantity, price, fee, reason, time)"
               " VALUES ('x', 'GOLD', 2, 100, 0.1, 'order', '2026-12-05T00:00:00+00:00')")
    db.commit()
    db.close()
    engine.close()
    out = tmp_path / "jurnal"
    assert jz.main(["--registry", str(reg), "--data-dir", str(tmp_path), "--account", str(tmp_path / "paper.sqlite"),
                    "--start", "2026-12-04", "--end", "2026-12-06", "--out-dir", str(out)]) == 0
    text = (out / "JURNAL.md").read_text(encoding="utf-8")
    assert "| 2026-12-05 | +10.00 $ |" in text and "10 050.00 $" in text and "+50.00 $" in text
    assert "SP500: DeepSeek a vrut BUY, intrarea a fost **blocată** de claude" in text
    assert "grok = știri" in text and "2 știri citite" in text
    day = (out / "zile" / "2026-12-05.md").read_text(encoding="utf-8")
    assert "Execuții în contul unic (1" in day and "| GOLD | cumpără |" in day and "| +1 |" in day
    assert "fără rulare" in (out / "zile" / "2026-12-06.md").read_text(encoding="utf-8")
    rows = list(csv.DictReader(open(out / "tranzactii.csv", encoding="utf-8")))
    assert rows[0]["piata"] == "GOLD" and rows[0]["stare"] == "deschisă"
    assert [r["zi"] for r in csv.DictReader(open(out / "zile.csv", encoding="utf-8"))] == \
        ["2026-12-04", "2026-12-05", "2026-12-06"]


def test_before_the_test_starts_nothing_is_written(tmp_path, capsys):
    reg = _registry(tmp_path, [])
    assert jz.main(["--registry", str(reg), "--data-dir", str(tmp_path), "--start", "2026-12-04",
                    "--end", "2026-12-03", "--out-dir", str(tmp_path / "j")]) == 0
    assert "nu a început" in capsys.readouterr().out and not (tmp_path / "j").exists()


def test_council_stores_the_reasons_for_the_journal(tmp_path):
    from decimal import Decimal
    from src.bnd import council_daily as cd
    from src.bnd import council_roles as cr
    from src.bnd.market_data import load_csv
    from tests.test_multi_market_cli import write_markets
    write_markets(tmp_path, ["SP500"], days=300)
    data = {"SP500": load_csv(tmp_path / "SP500.csv")}
    now = data["SP500"][-1].open_time + timedelta(days=1)
    registry = DecisionRegistry(tmp_path / "r.sqlite")
    news = {"markets": {"SP500": {"status": "ok", "items": [{"title": "Titlu", "url": "", "source": "x",
                                                              "published": now.isoformat(), "collected": now.isoformat()}]}}}
    cd.run_markets(data, ["SP500"], cd.simulated_gateway(), registry, now.replace(tzinfo=timezone.utc),
                   Decimal("0.6"), news=news, roles=cr.load_config(), events=[])
    meta = registry.meta(f"{now.date()}:SP500")
    assert "deepseek" in meta["reasons"] and meta["headlines"] == ["Titlu"]
