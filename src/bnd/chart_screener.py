"""Chart Screener (pasul 6 din planul versiunii următoare; B.2 din BND 2.0), gratuit, pe lumânări zilnice închise.

Caută trei configurații și întoarce pentru fiecare candidat: piața, configurația, direcția, intervalul, momentul
semnalului, condiția de invalidare, scorul și motivele. Datele lipsă (volum zero, istoric scurt) sunt marcate, nu
ghicite. Spre consiliu merge doar o listă limitată (``limit``), ca bugetul AI să rămână controlat.

- **breakout**: închiderea peste maximul (sub minimul) ultimelor 20 de zile; invalidare: închidere înapoi sub nivel;
- **trend**: SMA 20 > SMA 50 > SMA 100 (sau invers) și preț de aceeași parte; invalidare: închidere dincolo de SMA 50;
- **revenire la medie**: închiderea la peste 2 abateri standard de media pe 20 de zile; invalidare: încă 1 abatere.

Doar lumânări închise: ultima lumânare e considerată închisă (rularea se face după închiderea zilei).
"""

from math import sqrt

MIN_CANDLES = 101


def _sma(values, n):
    return sum(values[-n:]) / n


def _std(values, n):
    window = values[-n:]
    mean = sum(window) / n
    return sqrt(sum((v - mean) ** 2 for v in window) / (n - 1))


def scan_market(name: str, asset_class: str, candles) -> list:
    if len(candles) < MIN_CANDLES:
        return [{"market": name, "setup": None, "missing": f"istoric scurt ({len(candles)} zile, minim {MIN_CANDLES})"}]
    closes = [c.close for c in candles]
    last, when = candles[-1], candles[-1].open_time.date().isoformat()
    notes = []
    if all(c.volume == 0 for c in candles[-20:]):
        notes.append("fără volum în date (forex/indice sau sursă fără volum)")
    out = []
    prior = candles[-21:-1]
    high, low = max(c.high for c in prior), min(c.low for c in prior)
    atr = sum(c.high - c.low for c in candles[-14:]) / 14 or 1e-12
    if last.close > high:
        out.append({"setup": "breakout", "side": 1, "level": high, "score": (last.close - high) / atr,
                    "invalidation": f"închidere sub {high:.4g}",
                    "reasons": [f"închiderea {last.close:.4g} peste maximul pe 20 de zile {high:.4g}"]})
    elif last.close < low:
        out.append({"setup": "breakout", "side": -1, "level": low, "score": (low - last.close) / atr,
                    "invalidation": f"închidere peste {low:.4g}",
                    "reasons": [f"închiderea {last.close:.4g} sub minimul pe 20 de zile {low:.4g}"]})
    s20, s50, s100 = _sma(closes, 20), _sma(closes, 50), _sma(closes, 100)
    if s20 > s50 > s100 and last.close > s20:
        out.append({"setup": "trend", "side": 1, "level": s50, "score": (s20 / s100 - 1) * 10,
                    "invalidation": f"închidere sub SMA 50 ({s50:.4g})",
                    "reasons": ["SMA 20 > SMA 50 > SMA 100, prețul peste SMA 20"]})
    elif s20 < s50 < s100 and last.close < s20:
        out.append({"setup": "trend", "side": -1, "level": s50, "score": (1 - s20 / s100) * 10,
                    "invalidation": f"închidere peste SMA 50 ({s50:.4g})",
                    "reasons": ["SMA 20 < SMA 50 < SMA 100, prețul sub SMA 20"]})
    sd = _std(closes, 20)
    if sd > 0:
        z = (last.close - s20) / sd
        if abs(z) > 2:
            side = -1 if z > 0 else 1
            stop = last.close + (sd if z > 0 else -sd)
            out.append({"setup": "revenire la medie", "side": side, "level": s20, "score": abs(z) - 2,
                        "invalidation": f"închidere {'peste' if z > 0 else 'sub'} {stop:.4g}",
                        "reasons": [f"la {z:+.1f} abateri standard de media pe 20 de zile"]})
    for c in out:
        c.update(market=name, asset_class=asset_class, interval="1d", signal_time=when,
                 direction="long" if c["side"] > 0 else "short", notes=notes, score=round(c["score"], 3))
    return out


def scan(data: dict, asset_classes: dict, limit: int = 10) -> dict:
    """Candidații ordonați după scor; ``shortlist`` = cel mult ``limit``, câte unul pe piață."""
    candidates, missing = [], {}
    for name, candles in data.items():
        for c in scan_market(name, asset_classes.get(name, "market"), candles):
            if c.get("setup") is None:
                missing[name] = c["missing"]
            else:
                candidates.append(c)
    candidates.sort(key=lambda c: -c["score"])
    shortlist, seen = [], set()
    for c in candidates:
        if c["market"] not in seen and len(shortlist) < limit:
            shortlist.append(c)
            seen.add(c["market"])
    return {"candidates": candidates, "shortlist": shortlist, "missing": missing}


def report(data: dict, asset_classes: dict, limit: int = 10, max_days: int = 10) -> str:
    """Lista scurtă, cu estimarea Time Machine: stop la invalidare (cel mult 3 ATR), țintă la 2× stopul."""
    from .time_machine import Plan, render, simulate
    result = scan(data, asset_classes, limit)
    lines = ["# Chart Screener + Time Machine", "",
             f"{len(result['candidates'])} configurații pe {len(data)} piețe; lista scurtă: {len(result['shortlist'])}.", ""]
    for c in result["shortlist"]:
        candles = data[c["market"]]
        price = candles[-1].close
        atr_pct = sum(x.high - x.low for x in candles[-14:]) / 14 / price * 100
        # Stopul: nivelul de invalidare, dar cel mult 3 ATR (un SMA 50 îndepărtat nu e un stop realist).
        stop_pct = max(0.5, min(3 * atr_pct, abs(price - c["level"]) / price * 100))
        plan = Plan(side=c["side"], target_pct=round(2 * stop_pct, 2), stop_pct=round(stop_pct, 2), max_days=max_days)
        lines.append(f"- **{c['market']}** ({c['setup']}, {c['direction']}, scor {c['score']}): "
                     f"{'; '.join(c['reasons'])}; invalidare: {c['invalidation']}.")
        lines.append(f"  - {render(c['market'], simulate(data[c['market']], plan))}")
    if result["missing"]:
        lines += ["", "Date lipsă: " + "; ".join(f"{k} ({v})" for k, v in sorted(result["missing"].items()))]
    lines += ["", "_Doar informație: nu deschide poziții; limitele de risc au veto._", ""]
    return "\n".join(lines)


def main(argv=None) -> int:
    import argparse
    import sys
    from pathlib import Path
    from .council_daily import ASSET_CLASS
    from .market_data import MarketDataError, load_csv
    parser = argparse.ArgumentParser(prog="chart_screener")
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--limit", type=int, default=10)
    parser.add_argument("--out", required=True, help="fișierul .md")
    args = parser.parse_args(argv)
    data = {}
    for path in sorted(Path(args.data_dir).glob("*.csv")):
        try:
            data[path.stem] = load_csv(path)
        except (MarketDataError, OSError, ValueError) as exc:
            print(f"{path.stem}: {exc}", file=sys.stderr)
    text = report(data, ASSET_CLASS, args.limit)
    Path(args.out).write_text(text, encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
