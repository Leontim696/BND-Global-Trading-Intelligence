"""Evaluarea fiecărei opinii AI (pasul 4 din planul versiunii următoare), gratuit, din registru și lumânări.

Completează ``council_analytics`` (rată, calibrare, Brier) cu ce lipsea:

- **MAE / MFE** pe agent: cea mai mare mișcare împotriva și în favoarea votului, în zilele orizontului;
- **degradarea**: rata de reușită pe săptămâni și diferența dintre prima și a doua jumătate a perioadei;
- **cost pe vot corect**, din costul facturat al fiecărui agent (urma de audit);
- **rolurile din cascadă**: câte voturi a dat fiecare AI în rolul lui, inclusiv Gemini în umbră (votează, nu contează);
- **vetourile lui Claude** și **oportunitățile respinse**: ce s-ar fi câștigat sau pierdut dacă se urma semnalul blocat,
  respectiv semnalul regulii când consiliul s-a abținut.

    python -m src.bnd.ai_evaluation --registry registry.sqlite --data-dir data --out evaluare [--since --until]
"""

import argparse
import json
import sys
from datetime import date, timedelta
from pathlib import Path

from . import council_analytics as ca
from .market_data import MarketDataError, load_csv

SIDE = {"BUY": 1, "SELL": -1, "HOLD": 0}
DEGRADATION_PP = 0.15        # scădere a ratei de reușită considerată semnal de degradare
MIN_HALF_CALLS = 10


def _vote(stages):
    vote, confidence = stages.get("initial", stages.get("final", ("HOLD", 0.0)))
    return vote, confidence


def _path(candles, day: str, horizon: int):
    """Închiderea de intrare (ultima de dinaintea zilei votului) și lumânările orizontului."""
    start = date.fromisoformat(day)
    before = [c for c in candles if c.open_time.date() < start]
    after = [c for c in candles if start <= c.open_time.date() < start + timedelta(days=horizon)]
    return (before[-1].close if before else None), after


def excursions(decisions: dict, data: dict) -> dict:
    """MAE/MFE medii pe agent, în procente, pentru voturile BUY/SELL."""
    out = {}
    for d in decisions.values():
        candles = data.get(d["symbol"])
        if not candles:
            continue
        entry, path = _path(candles, d["day"], d.get("horizon") or 5)
        if not entry or not path:
            continue
        up = max(c.high for c in path) / entry - 1
        down = min(c.low for c in path) / entry - 1
        for agent, stages in d["votes"].items():
            side = SIDE.get(_vote(stages)[0], 0)
            if not side:
                continue
            mfe, mae = (up, down) if side > 0 else (-down, -up)
            e = out.setdefault(agent, {"calls": 0, "mfe": 0.0, "mae": 0.0})
            e["calls"] += 1
            e["mfe"] += mfe
            e["mae"] += mae
    return {a: {"calls": e["calls"], "mfe_pct": 100 * e["mfe"] / e["calls"], "mae_pct": 100 * e["mae"] / e["calls"]}
            for a, e in out.items()}


def degradation(decisions: dict) -> dict:
    """Rata de reușită pe săptămâni și jumătăți, pe agent."""
    days = sorted({d["day"] for d in decisions.values()})
    if not days:
        return {}
    middle = days[len(days) // 2]
    out = {}
    for d in decisions.values():
        for agent, stages in d["votes"].items():
            side = SIDE.get(_vote(stages)[0], 0)
            if not side:
                continue
            hit = side * d["outcome"] > 0
            week = date.fromisoformat(d["day"]).isocalendar()
            e = out.setdefault(agent, {"weeks": {}, "halves": [[0, 0], [0, 0]]})
            w = e["weeks"].setdefault(f"{week[0]}-S{week[1]:02d}", [0, 0])
            w[0] += 1
            w[1] += hit
            half = e["halves"][d["day"] >= middle]
            half[0] += 1
            half[1] += hit
    result = {}
    for agent, e in out.items():
        first, second = (ca._rate(h, c) for c, h in e["halves"])
        enough = min(e["halves"][0][0], e["halves"][1][0]) >= MIN_HALF_CALLS
        drop = (first - second) if first is not None and second is not None else None
        result[agent] = {"weeks": {k: {"calls": c, "hit_rate": ca._rate(h, c)} for k, (c, h) in sorted(e["weeks"].items())},
                         "first_half": first, "second_half": second,
                         "degrading": bool(enough and drop is not None and drop >= DEGRADATION_PP)}
    return result


def cost_per_hit(decisions: dict) -> dict:
    out = {}
    for d in decisions.values():
        trace = (d["meta"].get("trace") or {}).get("agents") or {}
        for agent, info in trace.items():
            e = out.setdefault(agent, {"cost": 0.0, "calls": 0, "hits": 0})
            e["cost"] += float(info.get("cost_usd") or 0)
        for agent, stages in d["votes"].items():
            side = SIDE.get(_vote(stages)[0], 0)
            e = out.setdefault(agent, {"cost": 0.0, "calls": 0, "hits": 0})
            if side:
                e["calls"] += 1
                e["hits"] += side * d["outcome"] > 0
    return {a: {**e, "cost_per_hit": (e["cost"] / e["hits"]) if e["hits"] else None} for a, e in out.items()}


def roles(decisions: dict) -> dict:
    """Cascadă: pe agent, rolul și de câte ori a fost întrebat sau sărit."""
    out = {}
    for d in decisions.values():
        for agent, role in (d["meta"].get("roles") or {}).items():
            e = out.setdefault(agent, {"asked": 0, "skipped": 0, "roles": {}})
            if role == "neîntrebat":
                e["skipped"] += 1
            else:
                e["asked"] += 1
                e["roles"][role] = e["roles"].get(role, 0) + 1
    return out


def vetoes(decisions: dict) -> dict:
    """Vetourile lui Claude: câștigul semnalului blocat (pozitiv = vetoul a costat, negativ = a salvat)."""
    blocked = [d for d in decisions.values() if d["meta"].get("review") == "blocat"
               and d["meta"].get("net_before_review")]
    moves = [(1 if d["meta"]["net_before_review"] > 0 else -1) * d["outcome"] for d in blocked]
    return {"count": len(blocked), "saved": sum(m < 0 for m in moves), "cost": sum(m > 0 for m in moves),
            "blocked_mean_pct": (100 * sum(moves) / len(moves)) if moves else None}


def rejected(decisions: dict) -> dict:
    """Oportunitățile respinse: regula avea semnal, consiliul s-a abținut sau a fost blocat."""
    rows = []
    for decision_id, d in decisions.items():
        rule = d["meta"].get("bot_signal") or 0
        rule = (rule > 0) - (rule < 0)
        if rule and (d["vote"] == "HOLD" or d["uncertain"]):
            rows.append({"id": decision_id, "rule": rule, "move_pct": 100 * rule * d["outcome"]})
    wins = sum(r["move_pct"] > 0 for r in rows)
    return {"count": len(rows), "would_win": wins, "would_lose": len(rows) - wins,
            "mean_pct": (sum(r["move_pct"] for r in rows) / len(rows)) if rows else None,
            "worst": sorted(rows, key=lambda r: r["move_pct"])[:3],
            "best": sorted(rows, key=lambda r: -r["move_pct"])[:3]}


def evaluate(decisions: dict, data: dict) -> dict:
    return {"decisions": len(decisions), "scoreboard": ca.agent_scoreboard(decisions),
            "excursions": excursions(decisions, data), "degradation": degradation(decisions),
            "cost": cost_per_hit(decisions), "roles": roles(decisions), "vetoes": vetoes(decisions),
            "rejected": rejected(decisions)}


def _pct(x, sign=True):
    return "–" if x is None else (f"{x:+.2f}%" if sign else f"{x:.2f}%")


def _rate(x):
    return "–" if x is None else f"{100 * x:.1f}%"


def render(result: dict) -> str:
    lines = ["# Evaluarea fiecărui AI", "", f"{result['decisions']} decizii încheiate.", "",
             "| AI | Voturi BUY/SELL | Reușită | MFE mediu | MAE mediu | Cost | Cost pe vot corect | 1/2 → 2/2 |",
             "|---|---:|---:|---:|---:|---:|---:|---|"]
    agents = sorted(set(result["scoreboard"]) | set(result["cost"]))
    for a in agents:
        s, x = result["scoreboard"].get(a, {}), result["excursions"].get(a, {})
        c, g = result["cost"].get(a, {}), result["degradation"].get(a, {})
        trend = f"{_rate(g.get('first_half'))} → {_rate(g.get('second_half'))}" + (" ⚠ degradare" if g.get("degrading") else "")
        cph = c.get("cost_per_hit")
        lines.append(f"| {a} | {s.get('calls', 0)} | {_rate(s.get('hit_rate'))} | {_pct(x.get('mfe_pct'))} | "
                     f"{_pct(x.get('mae_pct'))} | {c.get('cost', 0):.2f} $ | {'–' if cph is None else f'{cph:.3f} $'} | {trend} |")
    if result["roles"]:
        lines += ["", "## Rolurile din cascadă", ""]
        for a, e in sorted(result["roles"].items()):
            what = ", ".join(f"{r} ({n})" for r, n in e["roles"].items()) or "–"
            lines.append(f"- {a}: întrebat de {e['asked']} ori, sărit de {e['skipped']} ori; {what}.")
    v = result["vetoes"]
    if v["count"]:
        lines += ["", "## Vetourile lui Claude", "",
                  f"{v['count']} semnale blocate: vetoul a evitat o pierdere de {v['saved']} ori și a ratat un câștig de "
                  f"{v['cost']} ori; semnalul blocat ar fi adus în medie {_pct(v['blocked_mean_pct'])}."]
    r = result["rejected"]
    lines += ["", "## Oportunitățile respinse", "",
              f"Regula avea semnal, consiliul nu a dat direcție: {r['count']} cazuri; ar fi câștigat {r['would_win']}, "
              f"ar fi pierdut {r['would_lose']}; în medie {_pct(r['mean_pct'])} pe caz."]
    for title, key in (("Cele mai mari ratări", "best"), ("Cele mai bune abțineri", "worst")):
        if r[key]:
            lines.append(f"- {title}: " + "; ".join(f"{x['id']} ({_pct(x['move_pct'])})" for x in r[key]))
    lines += ["", "_MFE/MAE: cea mai bună și cea mai rea mișcare în direcția votului, pe orizontul deciziei. "
              "Reușita: mișcarea la orizont, fără costuri._", ""]
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="ai_evaluation")
    parser.add_argument("--registry", required=True)
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--out", required=True, help="prefixul fișierelor (.md și .json)")
    parser.add_argument("--since")
    parser.add_argument("--until")
    args = parser.parse_args(argv)
    try:
        decisions = ca._rows(args.registry, since=args.since, until=args.until)
        data = {}
        for symbol in {d["symbol"] for d in decisions.values()}:
            path = Path(args.data_dir) / f"{symbol}.csv"
            if path.exists():
                data[symbol] = load_csv(path)
        result = evaluate(decisions, data)
    except (MarketDataError, OSError, ValueError) as exc:
        print("Error:", exc, file=sys.stderr)
        return 2
    Path(f"{args.out}.md").write_text(render(result), encoding="utf-8")
    Path(f"{args.out}.json").write_text(json.dumps(result, indent=1, ensure_ascii=False, default=str),
                                        encoding="utf-8")
    print(render(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
