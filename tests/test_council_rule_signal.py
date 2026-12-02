"""Consiliul primește semnalul regulii reale a contului (regime_switch), nu SMA 20/50 (1.12.2026)."""
from datetime import datetime, timedelta, timezone

from src.bnd.council_context import bot_signal, build_context
from src.bnd.market_data import Candle
from src.bnd.strategies import regime_switch, sma_crossover


def series(prices):
    t0 = datetime(2025, 1, 1, tzinfo=timezone.utc)
    return [Candle(t0 + timedelta(days=i), p, p * 1.01, p * 0.99, p, 1000.0) for i, p in enumerate(prices)]


def test_bot_signal_is_the_account_rule():
    # creștere lungă, apoi o oscilație: cele două reguli dau semnale diferite la final
    prices = [100 + i for i in range(120)] + [220 + (8 if i % 2 else -8) for i in range(40)]
    candles = series(prices)
    expected = regime_switch()(candles)
    assert bot_signal(candles) == (expected > 0) - (expected < 0)
    assert bot_signal(candles) in (-1, 0, 1)


def test_rule_differs_from_old_sma_somewhere():
    import math
    prices = [100 + 30 * math.sin(i / 9) + i * 0.2 for i in range(300)]
    diffs = 0
    for end in range(80, 300, 5):
        c = series(prices[:end])
        r = regime_switch()(c)
        diffs += ((r > 0) - (r < 0)) != sma_crossover(20, 50)(c)
    assert diffs > 0  # altfel testul de mai sus n-ar dovedi nimic


def test_context_names_the_real_rule():
    text = build_context("GOLD", series([100 + i * 0.5 for i in range(80)]))
    assert "regime_switch" in text and "SMA 20/50" not in text
