"""Refacerea comparației „consiliul față de regulă” cu regula REALĂ a contului (regime_switch), gratuit.

În testul 31.10–30.11.2026 consiliul a primit și a fost comparat cu semnalul SMA 20/50, nu cu regime_switch
(reparat prin PR #365). Acest modul recalculează, pentru fiecare decizie încheiată, semnalul regime_switch din
lumânările de până la momentul votului (fără date din viitor) și reface comparațiile. Nu face apeluri AI și nu
schimbă registrul (îl citește doar).

    python -m src.bnd.rule_recheck --registry registry.sqlite --data-dir data --out comparatie
"""

import argparse
import json
import sys
from copy import deepcopy
from datetime import date
from pathlib import Path

from . import council_analytics as ca
from .council_context import bot_signal
from .market_data import MarketDataError, load_csv


def _cutoff(decision_id: str, meta: dict) -> str:
    """Ultima lumânare pe care a văzut-o consiliul (din urma de audit), altfel ziua dinaintea votului."""
    through = (meta.get("trace") or {}).get("data_through")
    if through:
        return through[:10]
    day = date.fromisoformat(decision_id[:10])
    return date.fromordinal(day.toordinal() - 1).isoformat()


def recheck(decisions: dict, data: dict) -> dict:
    """Întoarce deciziile cu ``meta.bot_signal`` = regime_switch și statistica recalculării."""
    out, missing, changed, same = {}, [], 0, 0
    for decision_id, d in decisions.items():
        candles = data.get(d["symbol"])
        if not candles:
            missing.append(decision_id)
            continue
        cut = _cutoff(decision_id, d["meta"])
        upto = [c for c in candles if c.open_time.date().isoformat() <= cut]
        try:
            signal = bot_signal(upto) if len(upto) > 1 else 0
        except (ValueError, ZeroDivisionError):
            missing.append(decision_id)
            continue
        new = deepcopy(d)
        old = d["meta"].get("bot_signal") or 0
        new["meta"]["bot_signal_sma"] = old
        new["meta"]["bot_signal"] = signal
        changed += (old > 0) - (old < 0) != signal
        same += (old > 0) - (old < 0) == signal
        out[decision_id] = new
    return {"decisions": out, "missing": len(missing), "same_as_sma": same, "different_from_sma": changed}


def compare(decisions: dict, data: dict) -> dict:
    fixed = recheck(decisions, data)
    kept = {k: decisions[k] for k in fixed["decisions"]}          # aceeași bază pentru ambele comparații
    return {"decisions": len(kept), "missing_candles": fixed["missing"],
            "rule_signals": {"same_as_sma": fixed["same_as_sma"], "different": fixed["different_from_sma"]},
            "sma": {"strategies": ca.strategy_comparison(kept), "vs_rule": ca.council_vs_rule(kept)},
            "regime_switch": {"strategies": ca.strategy_comparison(fixed["decisions"]),
                              "vs_rule": ca.council_vs_rule(fixed["decisions"])}}


def _pct(x):
    return "–" if x is None else f"{x:+.2f}%"


def _rate(x):
    return "–" if x is None else f"{100 * x:.1f}%"


def _p(x):
    return "–" if x is None else f"{x:.3f}"


def render(result: dict) -> str:
    lines = ["# Consiliul față de regula reală a contului (regime_switch)", "",
             f"{result['decisions']} decizii încheiate recalculate (lumânări lipsă: {result['missing_candles']}). "
             f"Semnalul regime_switch a fost identic cu SMA 20/50 în {result['rule_signals']['same_as_sma']} "
             f"decizii și diferit în {result['rule_signals']['different']}.", "",
             "| Strategie | Apeluri (SMA) | Reușită (SMA) | Medie (SMA) | Apeluri (regime) | Reușită (regime) | Medie (regime) |",
             "|---|---:|---:|---:|---:|---:|---:|"]
    labels = {"bot": "Doar regula", "council": "Consiliul (vot)", "lean": "Înclinația consiliului",
              "hybrid": "Hibrid (consiliu + regulă de acord)"}
    for key, label in labels.items():
        a, b = result["sma"]["strategies"][key], result["regime_switch"]["strategies"][key]
        lines.append(f"| {label} | {a['calls']} | {_rate(a['hit_rate'])} | {_pct(a['mean_return_pct'])} | "
                     f"{b['calls']} | {_rate(b['hit_rate'])} | {_pct(b['mean_return_pct'])} |")
    for name, key in (("SMA 20/50 (cum era în raport)", "sma"), ("regime_switch (regula reală)", "regime_switch")):
        v = result[key]["vs_rule"]
        lines += ["", f"## Față de {name}", "",
                  f"- Decizii comparabile: {v['comparable']}; același sens {v['same']}, sens opus {v['opposite']}, "
                  f"consiliul s-a abținut {v['abstain']} (acord {_rate(v['agreement_rate'])}).",
                  f"- La sens opus: consiliul a avut dreptate de {v['opposite_council_wins']} ori, regula de "
                  f"{v['opposite_rule_wins']} ori (p = {_p(v['opposite_sign_test_p'])}).",
                  f"- Când consiliul s-a abținut, regula ar fi adus în medie {_pct(v['abstain_rule_mean_pct'])} pe decizie.",
                  f"- Valoarea abaterilor consiliului: {_pct(v['differ_mean_pct'])} pe decizie ({v['differ_calls']}).",
                  f"- {v['verdict']}"]
    lines += ["", "_Mișcarea prețului în direcția aleasă, la 5 zile, fără costuri; o singură lună în scădere._", ""]
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="rule_recheck")
    parser.add_argument("--registry", required=True)
    parser.add_argument("--data-dir", required=True)
    parser.add_argument("--out", required=True, help="prefixul fișierelor (.md și .json)")
    args = parser.parse_args(argv)
    try:
        decisions = ca._rows(args.registry)
        data = {}
        for symbol in {d["symbol"] for d in decisions.values()}:
            path = Path(args.data_dir) / f"{symbol}.csv"
            if path.exists():
                data[symbol] = load_csv(path)
        result = compare(decisions, data)
    except (MarketDataError, OSError, ValueError) as exc:
        print("Error:", exc, file=sys.stderr)
        return 2
    Path(f"{args.out}.md").write_text(render(result), encoding="utf-8")
    Path(f"{args.out}.json").write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding="utf-8")
    print(render(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
