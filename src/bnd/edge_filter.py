"""Filtrul de avantaj insuficient (pasul 5 din planul versiunii următoare; D.1 și E.1 din BND 2.0).

O intrare nouă se face doar dacă semnalul strategiei a avut, pe aceeași piață, un avantaj care acoperă costurile
cu o marjă de incertitudine. Altfel contul rămâne în numerar pe acea piață, cu motivul scris (numerarul e o
alocare validă: fără număr minim de tranzacții, fără procent obligatoriu investit).

Calcul, doar din trecut (fără date din viitor): pentru fiecare zi din ultimele ``LOOKBACK`` în care strategia
avea semnal, mișcarea în direcția semnalului pe ``HORIZON`` zile. Avantajul așteptat = media lor; limita de jos =
media − ``Z`` × eroarea standard; costul = comision + alunecare dus-întors + finanțare pe orizont. Intrarea trece
doar dacă limita de jos > cost și sunt cel puțin ``MIN_SAMPLES`` cazuri.

Pozițiile existente nu sunt închise de filtru (ieșirile au regulile lor); filtrul oprește doar intrările noi și
întoarcerile. Opțiune de cont (``--edge-filter``), oprită implicit: pragurile se validează întâi într-un cont
paralel (D.11), nu se schimbă contul principal.
"""

from math import sqrt

LOOKBACK = 250
HORIZON = 5
MIN_SAMPLES = 30
Z = 1.0


def signal_series(strategy, candles, history_cls) -> list:
    """Semnalul strategiei la fiecare zi, în ordine (strategiile pot ține stare, deci de la început)."""
    return [strategy(history_cls(candles, end)) for end in range(1, len(candles) + 1)]


def round_trip_cost(fee_pct: float, slippage_pct: float, carry_pct_annual: float = 0.0,
                    horizon: int = HORIZON) -> float:
    return 2 * (fee_pct + slippage_pct) / 100 + carry_pct_annual / 100 * horizon / 365


def assess(candles, signals, cost: float, lookback: int = LOOKBACK, horizon: int = HORIZON,
           min_samples: int = MIN_SAMPLES, z: float = Z) -> dict:
    """``signals[i]`` = semnalul cunoscut după lumânarea ``i``; mișcarea e de la închiderea ``i`` la ``i + horizon``."""
    moves = []
    last = len(candles) - 1 - horizon
    for i in range(max(0, last - lookback + 1), last + 1):
        s = signals[i]
        if s and candles[i].close > 0:
            side = 1 if s > 0 else -1
            moves.append(side * (candles[i + horizon].close / candles[i].close - 1))
    n = len(moves)
    if n < min_samples:
        return {"ok": False, "reason": f"date insuficiente ({n} cazuri, minim {min_samples})", "samples": n,
                "mean": None, "lower": None, "cost": cost}
    mean = sum(moves) / n
    var = sum((m - mean) ** 2 for m in moves) / (n - 1)
    lower = mean - z * sqrt(var / n)
    ok = lower > cost
    reason = None if ok else (f"avantaj insuficient: {100 * mean:+.2f}% pe {horizon} zile (limita de jos "
                              f"{100 * lower:+.2f}%) față de costuri de {100 * cost:.2f}%")
    return {"ok": ok, "reason": reason, "samples": n, "mean": mean, "lower": lower, "cost": cost}


def is_new_entry(current: float, target: float) -> bool:
    """Intrare nouă: din numerar sau întoarcere long ↔ short (creșterea unei poziții existente nu e filtrată)."""
    if not target:
        return False
    return not current or (current > 0) != (target > 0)
