"""Consiliul „DeepSeek + știri” (testul de 2 săptămâni din 12.2026, cerut de proprietar pe 3.12.2026).

Alegerea: pe aceleași 1846 de decizii ale testului 31.10–30.11, DeepSeek a adus cea mai mare valoare pe decizie
(+3,49% la 5 zile, interval 95% [+3,14; +3,76]) și cea mai mare îndemânare peste un vot aleator cu aceeași
înclinație (+1,22% pe decizie). E și singurul care a votat și BUY (273 de voturi), nu aproape numai SELL, și cel
mai ieftin (0,003 $ pe vot corect). GPT, Grok și Claude au avut o rată de reușită mai mare pe vot, dar au votat
rar și aproape numai SELL, într-o lună în scădere.

Rolurile:

- **DeepSeek decide**: e întrebat pe toate piețele, cu prețurile; votul lui e semnalul (BUY = +1, SELL = −1,
  HOLD = 0), adică poziția întreagă din partea AI a contului hibrid.
- **GPT, Grok, Claude și Gemini analizează știrile**: sunt întrebați doar pe piețele cu știri noi (``news_feed``),
  doar cu știrile (fără prețuri), și răspund BUY / SELL / HOLD = știri pozitive / negative / fără impact.
  Ei nu pot deschide sau mări o poziție. Pot doar **restrânge**: dacă cel puțin ``BLOCK_VOTES`` analiști văd
  știri clar contrare direcției lui DeepSeek (încredere ≥ ``BLOCK_CONFIDENCE``), intrarea se blochează
  (``risk_actions.BLOCK_ENTRY``). Voturile lor se notează și se evaluează la 5 zile, ca orice vot
  (etapa 1 din 3e: se măsoară întâi dacă știrile au valoare).

Doar bani virtuali.
"""

from .council_cascade import _side
from .decision_rules import CouncilDecision, DecisionRule
from .fusion_council import AGENTS, FusionCouncil, Vote
from .news_feed import context as news_context

DECIDER = "deepseek"
ANALYSTS = ("gpt", "grok", "claude", "gemini")
ROLES = {"deepseek": "decide", **{a: "știri" for a in ANALYSTS}}
BLOCK_VOTES = 2
BLOCK_CONFIDENCE = 0.6


def news_check(side: int, analyst_opinions: dict) -> tuple[str | None, list]:
    """(„blocat de știri” sau None, analiștii care au văzut știri contrare puternice)."""
    if not side:
        return None, []
    against = sorted(a for a, o in analyst_opinions.items()
                     if _side(o.vote) == -side and o.confidence >= BLOCK_CONFIDENCE)
    return ("blocat" if len(against) >= BLOCK_VOTES else None), against


def _decision(signal: int, vote, note: str | None, news_net: int) -> CouncilDecision:
    final = Vote.BUY if signal > 0 else Vote.SELL if signal < 0 else Vote.HOLD
    reasons = [f"DeepSeek: {getattr(vote, 'value', 'fără răspuns')}", f"Știri: net {news_net:+d}"]
    if note:
        reasons.append(f"Știrile: {note}")
    support = {v.value: float(v == final) for v in Vote}
    return CouncilDecision(final, DecisionRule.CASCADE, support,
                           (DECIDER,) if vote == final else (), () if vote == final else (DECIDER,),
                           signal == 0, tuple(reasons))


def run(runner, asset_class: str, market: str, context: str, round_budget, news_entry: dict | None) -> dict:
    """O piață. Același format ca ``council_cascade.run`` (net, roluri, verificare), plus știrile."""
    budget = runner.new_budget(round_budget)
    records, opinions = {}, {}

    def step(agents, text):
        for record, response in runner.ask(agents, asset_class, market, text, budget):
            records[record["agent"]] = record
            if response is not None:
                opinions[record["agent"]] = response.to_opinion()

    step([DECIDER], context)
    news_text = news_context(market, news_entry)
    if news_text:
        step(list(ANALYSTS), news_text)
    vote = getattr(opinions.get(DECIDER), "vote", None)
    side = _side(vote)
    analysts = {a: opinions[a] for a in ANALYSTS if a in opinions}
    news_net = sum(_side(o.vote) for o in analysts.values())
    note, against = news_check(side, analysts)
    signal = 0 if note else side
    for agent in AGENTS:
        records.setdefault(agent, {"agent": agent, "status": "neintrebat", "attempts": []})
    council = FusionCouncil()
    for opinion in opinions.values():
        council.submit(opinion)
    asked = [a for a, r in records.items() if r["status"] != "neintrebat"]
    status = (news_entry or {}).get("status", "lipsă")
    return {
        "market": asset_class, "symbol": market,
        "complete": all(a in opinions for a in asked),
        "agents": records, "spent_usd": str(budget.spent), "round_budget_usd": str(budget.round_usd),
        "council": council, "audit": council.audit_log(),
        "decision": _decision(signal, vote, note, news_net),
        "net": signal, "net_before_review": side, "review": note,
        "signal": float(signal),                       # un singur vot decide: poziția întreagă din partea AI
        "news": {"status": status, "items": len((news_entry or {}).get("items", [])), "net": news_net,
                 "against": against},
        "roles": {a: (ROLES[a] if a in asked else "neîntrebat") for a in AGENTS},
        "note": None,
    }
