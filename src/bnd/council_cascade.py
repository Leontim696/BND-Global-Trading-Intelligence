"""Consiliul în cascadă: fiecare AI are un rol, nu toți votează peste tot (testul de 2 săptămâni din 12.2026).

Rolurile, alese din rezultatele testului 31.10–30.11.2026 (aprobate de proprietar pe 3.12.2026):

- **DeepSeek, filtrul**: e întrebat pe toate piețele. E cel mai ieftin, a votat cel mai des și a avut
  aproape același rezultat ca GPT.
- **GPT, votul principal**: e întrebat doar unde regula contului (regime_switch) are semnal și DeepSeek a
  votat BUY sau SELL. Are o rată mare de reușită, dar e cel mai scump.
- **Grok, piețele crypto**: votează pe crypto și memecoin (al doilea vot acolo).
- **Claude, verificarea riscului**: e întrebat doar când voturile de mai sus dau o poziție întreagă
  (|net| ≥ 2). Nu adaugă vot: un vot în sens opus BLOCHEAZĂ tranzacția (net = 0), iar HOLD o reduce la
  jumătate (|net| = 1). A fost cel mai precis, dar a votat rar.
- **Gemini, în umbră**: e întrebat pe toate piețele, votul lui se notează și se evaluează, dar nu intră
  în semnal. Rămâne după test doar dacă aduce ceva.

Semnalul pentru cont rămâne cel de până acum (``crypto_signals``): net = BUY − SELL al agenților care
votează; 1 vot net = jumătate de poziție, 2 sau mai multe = poziție întreagă. Doar bani virtuali.
"""

from .decision_rules import CouncilDecision, DecisionRule
from .fusion_council import AGENTS, FusionCouncil, Vote

ROLES = {"deepseek": "filtru", "gpt": "vot principal", "grok": "crypto",
         "claude": "verificare risc", "gemini": "umbră"}
CRYPTO_CLASSES = frozenset({"crypto", "memecoin"})
VOTERS = ("deepseek", "gpt", "grok")          # doar acești agenți intră în „net”
FULL_POSITION_NET = 2                         # de la acest net în sus întreabă Claude


def _side(vote: Vote | None) -> int:
    return {Vote.BUY: 1, Vote.SELL: -1}.get(vote, 0)


def needs_gpt(rule_signal: int, deepseek_vote: Vote | None) -> bool:
    return rule_signal != 0 and deepseek_vote in (Vote.BUY, Vote.SELL)


def needs_grok(asset_class: str) -> bool:
    return asset_class in CRYPTO_CLASSES


def review(net: int, claude_vote: Vote | None) -> tuple[int, str | None]:
    """Verificarea lui Claude: (net după verificare, ce s-a întâmplat)."""
    if claude_vote is None or net == 0:
        return net, None
    direction = 1 if net > 0 else -1
    if _side(claude_vote) == -direction:
        return 0, "blocat"
    if claude_vote == Vote.HOLD and abs(net) > 1:
        return direction, "redus"
    return net, "confirmat"


def decision(net: int, voters: dict, note: str | None) -> CouncilDecision:
    vote = Vote.BUY if net > 0 else Vote.SELL if net < 0 else Vote.HOLD
    reasons = [f"Cascadă: net {net:+d} din {', '.join(sorted(voters)) or 'niciun vot'}"]
    if note:
        reasons.append(f"Verificarea riscului (Claude): {note}")
    total = len(voters) or 1
    support = {v.value: sum(o == v for o in voters.values()) / total for v in Vote}
    return CouncilDecision(vote, DecisionRule.CASCADE, support,
                           tuple(a for a, v in voters.items() if v == vote),
                           tuple(a for a, v in voters.items() if v != vote),
                           net == 0, tuple(reasons))


def run(runner, asset_class: str, market: str, context: str, round_budget, rule_signal: int) -> dict:
    """O piață, în pași. Același format ca ``CouncilRunner.run_round``, plus net, roluri și verificare."""
    budget = runner.new_budget(round_budget)
    records, opinions = {}, {}

    def step(agents):
        for record, response in runner.ask(agents, asset_class, market, context, budget):
            records[record["agent"]] = record
            if response is not None:
                opinions[record["agent"]] = response.to_opinion()

    step(["deepseek", "gemini"])
    second = []
    if needs_gpt(rule_signal, getattr(opinions.get("deepseek"), "vote", None)):
        second.append("gpt")
    if needs_grok(asset_class):
        second.append("grok")
    if second:
        step(second)
    voters = {a: opinions[a].vote for a in VOTERS if a in opinions}
    net = before = sum(_side(v) for v in voters.values())
    note = None
    if abs(net) >= FULL_POSITION_NET:
        step(["claude"])
        net, note = review(net, getattr(opinions.get("claude"), "vote", None))
        if "claude" not in opinions:
            net, note = (1 if net > 0 else -1), "fără răspuns: poziție redusă la jumătate"
    for agent in AGENTS:
        records.setdefault(agent, {"agent": agent, "status": "neintrebat", "attempts": []})
    council = FusionCouncil()
    for opinion in opinions.values():
        council.submit(opinion)
    asked = [a for a, r in records.items() if r["status"] != "neintrebat"]
    return {
        "market": asset_class, "symbol": market,
        "complete": all(a in opinions for a in asked),
        "agents": records, "spent_usd": str(budget.spent), "round_budget_usd": str(budget.round_usd),
        "council": council, "audit": council.audit_log(),
        "decision": decision(net, voters, note), "net": net, "net_before_review": before, "review": note,
        "roles": {a: (ROLES[a] if a in asked else "neîntrebat") for a in AGENTS},
        "note": None,
    }
