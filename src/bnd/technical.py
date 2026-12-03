"""Analiza tehnică completă pentru AI-ul care decide (testul din 4.12.2026, cerut de proprietar pe 3.12.2026).

Doar lumânări închise (nimic din viitor). Fiecare indicator lipsă din lipsă de istoric apare „n/a”, nu ghicit.

- **Fibonacci**: retragerile (23,6 / 38,2 / 50 / 61,8 / 78,6%) și extensiile (127,2 / 161,8%) ale ultimei mișcări
  mari (maximul și minimul pe 120 de zile, în ordinea în care au apărut), cu nivelul cel mai apropiat de preț;
- **MACD** (12, 26, 9): linia, semnalul, histograma și ultima încrucișare;
- **Bollinger** (20, 2): poziția prețului în bandă (%B) și lățimea benzii;
- **ATR** (14) în procente din preț; **Stochastic** (14, 3); **ADX** (14) cu +DI/−DI (puterea și sensul trendului);
- **suport și rezistență**: minimele și maximele pe 20 și 60 de zile, plus pivotul clasic al ultimei zile;
- **volum**: media pe 20 de zile față de cea pe 60 (dacă sursa are volum).
"""

from typing import Sequence

from .market_data import Candle

FIB_RETRACE = (0.236, 0.382, 0.5, 0.618, 0.786)
FIB_EXTEND = (1.272, 1.618)
FIB_WINDOW = 120


def _ema(values, period):
    if len(values) < period:
        return []
    k = 2 / (period + 1)
    out = [sum(values[:period]) / period]
    for v in values[period:]:
        out.append(v * k + out[-1] * (1 - k))
    return out


def fibonacci(candles: Sequence[Candle], window: int = FIB_WINDOW) -> dict | None:
    part = candles[-window:]
    if len(part) < 20:
        return None
    hi_i = max(range(len(part)), key=lambda i: part[i].high)
    lo_i = min(range(len(part)), key=lambda i: part[i].low)
    hi, lo = part[hi_i].high, part[lo_i].low
    if hi <= lo:
        return None
    up = lo_i < hi_i                                  # mișcare în sus (minim, apoi maxim)
    span = hi - lo
    levels = {f"{100 * r:.1f}%": (hi - r * span if up else lo + r * span) for r in FIB_RETRACE}
    levels.update({f"ext {100 * r:.1f}%": (lo + r * span if up else hi - r * span) for r in FIB_EXTEND})
    price = candles[-1].close
    nearest = min(levels, key=lambda k: abs(levels[k] - price))
    return {"direction": "în sus" if up else "în jos", "high": hi, "low": lo, "levels": levels,
            "nearest": nearest, "nearest_gap_pct": 100 * (price / levels[nearest] - 1),
            "retraced_pct": 100 * ((hi - price) / span if up else (price - lo) / span)}


def macd(closes):
    fast, slow = _ema(closes, 12), _ema(closes, 26)
    if not slow:
        return None
    line = [f - s for f, s in zip(fast[len(fast) - len(slow):], slow)]
    signal = _ema(line, 9)
    if len(signal) < 2:
        return None
    hist = [l - s for l, s in zip(line[len(line) - len(signal):], signal)]
    cross = None
    for back in range(1, min(10, len(hist))):
        if (hist[-back] > 0) != (hist[-back - 1] > 0):
            cross = ("în sus" if hist[-back] > 0 else "în jos", back - 1)
            break
    return {"line": line[-1], "signal": signal[-1], "hist": hist[-1], "cross": cross}


def bollinger(closes, period=20, k=2.0):
    if len(closes) < period:
        return None
    window = closes[-period:]
    mean = sum(window) / period
    sd = (sum((c - mean) ** 2 for c in window) / period) ** 0.5
    if sd == 0:
        return None
    upper, lower = mean + k * sd, mean - k * sd
    return {"pct_b": (closes[-1] - lower) / (upper - lower), "width_pct": 100 * (upper - lower) / mean}


def _true_ranges(candles):
    return [max(c.high - c.low, abs(c.high - p.close), abs(c.low - p.close)) for p, c in zip(candles, candles[1:])]


def atr_pct(candles, period=14):
    tr = _true_ranges(candles)
    if len(tr) < period:
        return None
    return 100 * (sum(tr[-period:]) / period) / candles[-1].close


def stochastic(candles, period=14, smooth=3):
    if len(candles) < period + smooth:
        return None
    ks = []
    for end in range(len(candles) - smooth + 1, len(candles) + 1):
        w = candles[end - period:end]
        hi, lo = max(c.high for c in w), min(c.low for c in w)
        ks.append(50.0 if hi == lo else 100 * (w[-1].close - lo) / (hi - lo))
    return {"k": ks[-1], "d": sum(ks) / len(ks)}


def adx(candles, period=14):
    if len(candles) < 2 * period + 1:
        return None
    plus, minus = [], []
    for p, c in zip(candles, candles[1:]):
        up, down = c.high - p.high, p.low - c.low
        plus.append(up if up > down and up > 0 else 0.0)
        minus.append(down if down > up and down > 0 else 0.0)
    tr = _true_ranges(candles)

    def wilder(values):
        out = [sum(values[:period])]
        for v in values[period:]:
            out.append(out[-1] - out[-1] / period + v)
        return out

    trs, ps, ms = wilder(tr), wilder(plus), wilder(minus)
    pdi = [100 * p / t if t else 0 for p, t in zip(ps, trs)]
    mdi = [100 * m / t if t else 0 for m, t in zip(ms, trs)]
    dx = [100 * abs(p - m) / (p + m) if p + m else 0 for p, m in zip(pdi, mdi)]
    if len(dx) < period:
        return None
    adx_v = sum(dx[:period]) / period
    for v in dx[period:]:
        adx_v = (adx_v * (period - 1) + v) / period
    return {"adx": adx_v, "plus_di": pdi[-1], "minus_di": mdi[-1]}


def levels(candles):
    last = candles[-1]
    out = {}
    for days in (20, 60):
        w = candles[-days:]
        if len(w) == days:
            out[days] = (min(c.low for c in w), max(c.high for c in w))
    pivot = (last.high + last.low + last.close) / 3
    return out, {"P": pivot, "R1": 2 * pivot - last.low, "S1": 2 * pivot - last.high}


def volume_trend(candles):
    v20 = [c.volume for c in candles[-20:]]
    v60 = [c.volume for c in candles[-60:]]
    if len(v60) < 60 or not any(v60):
        return None
    a, b = sum(v20) / 20, sum(v60) / 60
    return 100 * (a / b - 1) if b else None


def describe(candles: Sequence[Candle], fmt=lambda p: f"{p:.4g}") -> list:
    """Rândurile de text pentru context (în română)."""
    closes = [c.close for c in candles]
    out = ["Analiză tehnică extinsă:"]
    f = fibonacci(candles)
    if f:
        lv = ", ".join(f"{k} {fmt(v)}" for k, v in f["levels"].items())
        out.append(f"- Fibonacci pe ultima mișcare mare ({f['direction']}, de la {fmt(f['low'] if f['direction'] == 'în sus' else f['high'])} "
                   f"la {fmt(f['high'] if f['direction'] == 'în sus' else f['low'])}): retras {f['retraced_pct']:.0f}%; "
                   f"cel mai apropiat nivel {f['nearest']} ({f['nearest_gap_pct']:+.1f}% față de preț). Niveluri: {lv}.")
    m = macd(closes)
    if m:
        cross = (f"; ultima încrucișare {m['cross'][0]} acum {m['cross'][1]} zile" if m["cross"] else "")
        out.append(f"- MACD(12,26,9): linie {m['line']:+.4g}, semnal {m['signal']:+.4g}, histogramă {m['hist']:+.4g}{cross}.")
    b = bollinger(closes)
    if b:
        out.append(f"- Bollinger(20,2): %B {b['pct_b']:.2f} (0 = banda de jos, 1 = banda de sus), lățime {b['width_pct']:.1f}%.")
    a = atr_pct(candles)
    s = stochastic(candles)
    d = adx(candles)
    parts = ([f"ATR(14) {a:.2f}% din preț"] if a is not None else []) + (
        [f"Stochastic(14,3) %K {s['k']:.0f}, %D {s['d']:.0f}"] if s else []) + (
        [f"ADX(14) {d['adx']:.0f} (+DI {d['plus_di']:.0f}, −DI {d['minus_di']:.0f})"] if d else [])
    if parts:
        out.append("- " + "; ".join(parts) + ".")
    ranges, pivot = levels(candles)
    sr = "; ".join(f"{days} de zile: suport {fmt(lo)}, rezistență {fmt(hi)}" for days, (lo, hi) in ranges.items())
    out.append(f"- Suport și rezistență: {sr}; pivotul zilei P {fmt(pivot['P'])}, R1 {fmt(pivot['R1'])}, S1 {fmt(pivot['S1'])}.")
    v = volume_trend(candles)
    out.append("- Volum: " + ("n/a (sursa nu are volum)" if v is None else f"media pe 20 de zile {v:+.0f}% față de cea pe 60") + ".")
    return out
