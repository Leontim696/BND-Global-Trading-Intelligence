"""Acțiuni de risc explicite, simetrice pe long și short (pasul 3 din planul versiunii următoare).

În BND „SELL” poate deschide un short, deci a coborî semnalul (BUY → HOLD → SELL) nu e o reducere de risc.
De aceea o restricție nu schimbă semnalul, ci limitează ponderea țintă față de poziția existentă:

- ``ALLOW``: ținta strategiei;
- ``BLOCK_ENTRY``: nicio poziție nouă și nicio întoarcere (long → short sau invers); poziția existentă
  poate doar să scadă sau să rămână;
- ``REDUCE_ONLY``: aceeași regulă la nivel de ordin (ca la oprirea de urgență);
- ``REDUCE_EXPOSURE``: ca BLOCK_ENTRY și cel mult jumătate din poziția existentă;
- ``CLOSE_POSITION``: poziția se închide.

Mai multe restricții pe aceeași piață: câștigă cea mai strictă. Un AI poate doar să adauge restricții, niciodată
să slăbească una a codului determinist.
"""

from enum import Enum


class RiskAction(str, Enum):
    ALLOW = "ALLOW"
    BLOCK_ENTRY = "BLOCK_ENTRY"
    REDUCE_ONLY = "REDUCE_ONLY"
    REDUCE_EXPOSURE = "REDUCE_EXPOSURE"
    CLOSE_POSITION = "CLOSE_POSITION"


STRICTNESS = {RiskAction.ALLOW: 0, RiskAction.BLOCK_ENTRY: 1, RiskAction.REDUCE_ONLY: 1,
              RiskAction.REDUCE_EXPOSURE: 2, RiskAction.CLOSE_POSITION: 3}
REDUCE_FACTOR = 0.5
LABELS = {RiskAction.ALLOW: "fără restricție", RiskAction.BLOCK_ENTRY: "intrare blocată",
          RiskAction.REDUCE_ONLY: "doar reducere", RiskAction.REDUCE_EXPOSURE: "expunere redusă la jumătate",
          RiskAction.CLOSE_POSITION: "poziție închisă"}


def combine(*actions) -> RiskAction:
    """Cea mai strictă dintre restricții (valorile necunoscute sau lipsă = ALLOW)."""
    parsed = [parse(a) for a in actions]
    return max(parsed, key=lambda a: STRICTNESS[a], default=RiskAction.ALLOW)


def parse(value) -> RiskAction:
    if isinstance(value, RiskAction):
        return value
    try:
        return RiskAction(str(value).upper())
    except ValueError:
        return RiskAction.ALLOW


def _reduce_only(current: float, target: float) -> float:
    if current == 0 or target == 0 or (current > 0) != (target > 0):
        return 0.0                                   # nicio intrare nouă și nicio întoarcere
    return target if abs(target) <= abs(current) else current


def apply(action, current: float, target: float) -> float:
    """Ponderea permisă, dată fiind poziția existentă (``current``) și ținta strategiei (``target``)."""
    action = parse(action)
    if action is RiskAction.ALLOW:
        return target
    if action is RiskAction.CLOSE_POSITION:
        return 0.0
    allowed = _reduce_only(current, target)
    if action is RiskAction.REDUCE_EXPOSURE:
        cap = abs(current) * REDUCE_FACTOR
        allowed = max(-cap, min(cap, allowed))
    return allowed


def apply_all(actions: dict, current: dict, target: dict) -> tuple[dict, dict]:
    """Aplică restricțiile pe toate piețele; întoarce ponderile și ce s-a schimbat (pentru raport)."""
    out, changed = dict(target), {}
    for name, action in (actions or {}).items():
        action = parse(action)
        if action is RiskAction.ALLOW or name not in target:
            continue
        before = target[name]
        out[name] = apply(action, current.get(name, 0.0), before)
        if out[name] != before:
            changed[name] = {"action": action.value, "target": before, "allowed": out[name]}
    return out, changed


def from_review(note: str | None) -> RiskAction:
    """Verificarea riscului din cascadă: un veto al lui Claude blochează intrarea pe toată poziția contului."""
    return RiskAction.BLOCK_ENTRY if note == "blocat" else RiskAction.ALLOW
