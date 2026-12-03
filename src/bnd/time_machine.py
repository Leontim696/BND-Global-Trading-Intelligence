"""Time Machine (pasul 6 din planul versiunii următoare; B.4 din BND 2.0), gratuit, doar din lumânări zilnice.

Pentru un plan de tranzacție (direcție, țintă, stop, durată maximă) estimează din istoric:
probabilitatea țintei, a stopului și a expirării, rezultatul mediu net după costuri și coada pierderilor.

- **bootstrap pe blocuri**: secvențe consecutive de randamente zilnice (păstrează aglomerarea volatilității);
- **configurații comparabile**: doar zilele de start cu volatilitate apropiată de cea de acum (aceeași treime);
- **gap-uri prin stop**: dacă o zi deschide dincolo de stop, ieșirea e la deschidere, nu la stop;
- **costuri**: comision + alunecare dus-întors și finanțare pe zilele ținute;
- numărul simulărilor e raportat separat de numărul **observațiilor distincte** (zilele de start reale);
- sub ``MIN_DISTINCT`` observații: „date insuficiente”, fără probabilități;
- seed-ul, parametrii și ultima lumânare folosită se salvează cu rezultatul (reproductibil).

Nu decide nimic singur: e o informație pentru plan; limitele deterministe de risc au veto.
"""

import random
from dataclasses import asdict, dataclass
from math import log, sqrt

MIN_DISTINCT = 60
VOL_WINDOW = 20


@dataclass(frozen=True)
class Plan:
    side: int                 # +1 long, -1 short
    target_pct: float         # ex. 4.0 = +4% în direcția poziției
    stop_pct: float           # ex. 2.0 = −2% împotriva poziției
    max_days: int = 10
    cost_pct: float = 0.2     # dus-întors
    carry_pct_annual: float = 0.0

    def __post_init__(self):
        if self.side not in (1, -1) or self.target_pct <= 0 or self.stop_pct <= 0 or self.max_days < 1:
            raise ValueError("Plan invalid: side ±1, țintă și stop > 0, durată ≥ 1")


def _vol(closes, end):
    rets = [log(closes[i] / closes[i - 1]) for i in range(end - VOL_WINDOW + 1, end + 1)]
    mean = sum(rets) / len(rets)
    return sqrt(sum((r - mean) ** 2 for r in rets) / (len(rets) - 1))


def _bars(candles):
    """(gap la deschidere, maxim, minim, închidere), relative la închiderea zilei anterioare."""
    out = []
    for prev, c in zip(candles, candles[1:]):
        p = prev.close
        out.append((c.open / p, c.high / p, c.low / p, c.close / p))
    return out


def comparable_starts(candles) -> list:
    """Indicii zilelor de start cu volatilitatea în aceeași treime ca azi (fără ultima zi)."""
    closes = [c.close for c in candles]
    if len(closes) <= VOL_WINDOW + 1:
        return []
    vols = {i: _vol(closes, i) for i in range(VOL_WINDOW, len(closes))}
    now = vols[len(closes) - 1]
    ranked = sorted(vols.values())
    third = len(ranked) // 3
    lo, hi = (ranked[0], ranked[third]) if now <= ranked[third] else (
        (ranked[third], ranked[2 * third]) if now <= ranked[2 * third] else (ranked[2 * third], ranked[-1]))
    return [i for i, v in vols.items() if lo <= v <= hi and i < len(closes) - 1]


def _walk(path, plan: Plan):
    """Simulează o tranzacție pe o secvență de bare relative; întoarce (rezultat, zile, ieșire)."""
    level = 1.0
    up, down = 1 + plan.target_pct / 100, 1 - plan.stop_pct / 100
    for day, (o, h, lo, c) in enumerate(path, start=1):
        o, h, lo, c = o * level, h * level, lo * level, c * level
        fav = (lambda x: x) if plan.side > 0 else (lambda x: 2 - x)      # în direcția poziției
        best, worst = (h, lo) if plan.side > 0 else (lo, h)
        if fav(o) <= down:
            return fav(o) - 1, day, "stop (gap)"
        if fav(worst) <= down:
            return down - 1, day, "stop"
        if fav(o) >= up or fav(best) >= up:
            return up - 1, day, "țintă"
        level = c
        if day == plan.max_days:
            return fav(c) - 1, day, "expirare"
    return fav(level) - 1, len(path), "expirare"


def simulate(candles, plan: Plan, runs: int = 2000, block: int = 5, seed: int = 7) -> dict:
    bars = _bars(candles)
    starts = comparable_starts(candles)
    meta = {"plan": asdict(plan), "runs": runs, "block": block, "seed": seed,
            "data_through": candles[-1].open_time.isoformat() if candles else None,
            "distinct_observations": len(starts)}
    if len(starts) < MIN_DISTINCT:
        return {**meta, "ok": False, "reason": f"date insuficiente ({len(starts)} zile comparabile, minim {MIN_DISTINCT})"}
    rng = random.Random(seed)
    counts, results = {"țintă": 0, "stop": 0, "stop (gap)": 0, "expirare": 0}, []
    for _ in range(runs):
        path = []
        while len(path) < plan.max_days:
            s = rng.choice(starts)                       # bara s+1 urmează zilei de start s
            path.extend(bars[s:s + block])
        result, days, exit_ = _walk(path[:plan.max_days], plan)
        net = result - plan.cost_pct / 100 - plan.carry_pct_annual / 100 * days / 365
        counts[exit_] += 1
        results.append(net)
    results.sort()
    tail = results[: max(1, runs // 20)]
    return {**meta, "ok": True,
            "p_target": counts["țintă"] / runs, "p_stop": (counts["stop"] + counts["stop (gap)"]) / runs,
            "p_gap_through_stop": counts["stop (gap)"] / runs, "p_expiry": counts["expirare"] / runs,
            "mean_net_pct": 100 * sum(results) / runs, "p5_net_pct": 100 * results[runs // 20],
            "tail_mean_pct": 100 * sum(tail) / len(tail)}


def render(market: str, r: dict) -> str:
    p = r["plan"]
    head = (f"{market}: {'long' if p['side'] > 0 else 'short'}, țintă {p['target_pct']}%, stop {p['stop_pct']}%, "
            f"cel mult {p['max_days']} zile")
    if not r["ok"]:
        return f"{head} — {r['reason']}."
    return (f"{head} — țintă {100 * r['p_target']:.0f}%, stop {100 * r['p_stop']:.0f}% "
            f"(din care gap {100 * r['p_gap_through_stop']:.0f}%), expirare {100 * r['p_expiry']:.0f}%; "
            f"rezultat mediu net {r['mean_net_pct']:+.2f}%, cele mai rele 5% {r['tail_mean_pct']:+.2f}% "
            f"({r['runs']} simulări din {r['distinct_observations']} zile reale comparabile, seed {r['seed']}).")
