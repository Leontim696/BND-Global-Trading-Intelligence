"""Rotația rolurilor între AI-uri (cerută de proprietar pe 3.12.2026), gratuit, din registrul consiliului.

DeepSeek decide mereu. Ceilalți își păstrează rolul cât timp aduc randament în el; cei care nu aduc își schimbă
rolurile între ei. Se calculează la începutul fiecărei runde zilnice, doar din decizii încheiate (la 5 zile).

**Valoarea în rol** (mișcarea prețului la 5 zile, fără costuri), doar de când AI-ul are rolul curent:

- rolurile care restrâng (``blocare`` / ``reducere``): pentru fiecare decizie unde AI-ul și-a aplicat efectul,
  ce a evitat: −efect × direcția lui DeepSeek × mișcarea (efect 1 la blocare, 0,5 la reducere). Pozitiv = a evitat
  o pierdere, negativ = a tăiat un câștig;
- ``a_doua_opinie`` (doar se măsoară): direcția votului × mișcarea, pe fiecare vot BUY/SELL.

Un AI **nu aduce randament** când valoarea lui e negativă după cel puțin ``min_evenimente`` evenimente și are
rolul de cel puțin ``pauza_zile`` zile. Atunci:

- doi sau mai mulți astfel de AI își rotesc rolurile între ei (fiecare îl ia pe al următorului);
- unul singur face schimb cu AI-ul aflat pe „a doua opinie” (rolul de rezervă, fără efect);
- dacă cel slab e chiar cel de pe „a doua opinie”, rămâne acolo (nu e promovat un AI care greșește).

Starea (atribuirea curentă, de când o are fiecare, istoricul schimbărilor) se ține în ``roluri-stare.json`` pe
ramura consiliului. Dacă proprietarul schimbă ``atribuire`` în ``config/roluri_ai.json``, atribuirea lui are
prioritate și rotația pornește de la ea.
"""

import json
from datetime import date
from pathlib import Path

from . import council_analytics as ca

LABEL_TO_ROLE = {"știri": "stiri", "avocatul diavolului": "avocatul_diavolului",
                 "evenimente economice": "evenimente", "a doua opinie": "a_doua_opinie"}
BENCH = "a_doua_opinie"
SIDE = {"BUY": 1, "SELL": -1, "HOLD": 0}


def load_state(path, config: dict, today: date) -> dict:
    base = dict(config["atribuire"])
    try:
        state = json.loads(Path(path).read_text(encoding="utf-8")) if path and Path(path).exists() else None
    except (OSError, ValueError):
        state = None
    if not state or state.get("baza") != base or set(state.get("atribuire", {})) != set(base):
        return {"baza": base, "atribuire": dict(base), "din": {a: today.isoformat() for a in base}, "istoric":
                (state or {}).get("istoric", []) + ([{"zi": today.isoformat(), "motiv": "atribuirea din config"}]
                                                     if state else [])}
    return state


def save_state(path, state: dict) -> None:
    if path:
        Path(path).write_text(json.dumps(state, indent=1, ensure_ascii=False), encoding="utf-8")


def role_values(decisions: dict, state: dict) -> dict:
    """{agent: {"rol", "valoare", "evenimente"}} pentru rolul curent, de când îl are."""
    out = {a: {"rol": r, "valoare": 0.0, "evenimente": 0} for a, r in state["atribuire"].items()}
    for d in decisions.values():
        meta = d["meta"]
        if meta.get("council_mode") != "roluri":
            continue
        side = meta.get("net_before_review") or 0
        news = meta.get("news") or {}
        for agent, label in (meta.get("roles") or {}).items():
            role = LABEL_TO_ROLE.get(label)
            entry = out.get(agent)
            if not entry or role != entry["rol"] or d["day"] < state["din"].get(agent, ""):
                continue
            if role == BENCH:
                vote = SIDE.get(d["votes"].get(agent, {}).get("initial", ("HOLD", 0))[0], 0)
                if vote:
                    entry["valoare"] += vote * d["outcome"]
                    entry["evenimente"] += 1
                continue
            effect = 1.0 if agent in news.get("blocked_by", []) else 0.5 if agent in news.get("reduced_by", []) else 0
            if effect and side:
                entry["valoare"] += -effect * side * d["outcome"]
                entry["evenimente"] += 1
    return out


def rotate(state: dict, values: dict, config: dict, today: date) -> list:
    """Aplică rotația pe ``state`` (în loc); întoarce schimbările făcute, ca text."""
    rot = config["rotatie"]
    if not rot["activ"]:
        return []
    held = {a: (today - date.fromisoformat(state["din"][a])).days for a in state["atribuire"]}
    weak = sorted((a for a, v in values.items()
                   if a not in config["inactivi"] and v["evenimente"] >= rot["min_evenimente"] and v["valoare"] < 0
                   and held[a] >= rot["pauza_zile"]), key=lambda a: values[a]["valoare"])
    current = state["atribuire"]
    if len(weak) == 1:
        bench = next((a for a, r in current.items() if r == BENCH and a not in config["inactivi"]), None)
        if bench is None or bench == weak[0]:
            return []
        weak = [weak[0], bench]
    if len(weak) < 2:
        return []
    roles = [current[a] for a in weak]
    new = {a: roles[(i + 1) % len(weak)] for i, a in enumerate(weak)}
    changes = []
    for a in weak:
        changes.append(f"{a}: {current[a]} → {new[a]} (valoare {100 * values[a]['valoare']:+.2f}% în "
                       f"{values[a]['evenimente']} evenimente)")
        current[a] = new[a]
        state["din"][a] = today.isoformat()
    state["istoric"].append({"zi": today.isoformat(), "schimbari": changes})
    return changes


def step(registry_path, state_path, config: dict, today: date) -> tuple[dict, list, dict]:
    """O zi: (atribuirea de folosit azi, schimbările, valorile). Starea se salvează."""
    state = load_state(state_path, config, today)
    decisions = ca._rows(registry_path, include_incomplete=True) if registry_path and Path(registry_path).exists() else {}
    values = role_values(decisions, state)
    changes = rotate(state, values, config, today)
    save_state(state_path, state)
    return dict(state["atribuire"]), changes, values
