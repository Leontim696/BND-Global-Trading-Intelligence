"""Consiliul în cascadă: cine e întrebat, cum se calculează semnalul și verificarea riscului (Claude)."""

from datetime import timedelta
from decimal import Decimal

import pytest

from src.bnd import council_cascade as cc
from src.bnd import council_daily as cd
from src.bnd.ai_gateway import AIGateway, AIResponse, GatewayMode
from src.bnd.council_runner import CouncilRunner
from src.bnd.crypto_signals import build_signals
from src.bnd.decision_registry import DecisionRegistry
from src.bnd.fusion_council import AGENTS, Vote
from src.bnd.market_data import load_csv
from tests.test_multi_market_cli import write_markets


class Fixed:
    """Agent cu vot fix; ține minte de câte ori a fost întrebat."""

    def __init__(self, agent, vote, calls):
        self.agent, self.vote, self.calls = agent, vote, calls

    def expected_model(self):
        return f"fix-{self.agent}"

    def analyze(self, request):
        self.calls.append((self.agent, request.symbol))
        return AIResponse(self.agent, self.vote, "motiv", 0.7, f"fix-{self.agent}", 0, 0)


def gateway(votes, calls):
    g = AIGateway(GatewayMode.MOCK)
    for agent in AGENTS:
        g.register(agent, Fixed(agent, votes.get(agent, Vote.HOLD), calls))
    return g


def run(votes, asset_class="index", rule=1):
    calls = []
    runner = CouncilRunner(gateway(votes, calls), sleep=lambda _: None)
    out = cc.run(runner, asset_class, "X", "context", Decimal("0.6"), rule)
    return out, sorted({a for a, _ in calls})


def test_deepseek_and_gemini_are_always_asked_and_gemini_never_counts():
    out, asked = run({"deepseek": Vote.HOLD, "gemini": Vote.BUY}, rule=1)
    assert asked == ["deepseek", "gemini"]
    assert out["net"] == 0 and out["decision"].vote == Vote.HOLD
    assert out["roles"]["gemini"] == "umbră" and out["roles"]["gpt"] == "neîntrebat"
    assert out["agents"]["gpt"]["status"] == "neintrebat"


def test_gpt_only_when_the_rule_and_deepseek_both_have_a_signal():
    _, asked = run({"deepseek": Vote.BUY}, rule=0)
    assert "gpt" not in asked
    _, asked = run({"deepseek": Vote.HOLD}, rule=1)
    assert "gpt" not in asked
    out, asked = run({"deepseek": Vote.SELL, "gpt": Vote.HOLD}, rule=1)
    assert "gpt" in asked and out["net"] == -1


def test_grok_votes_only_on_crypto_and_memecoins():
    _, asked = run({"deepseek": Vote.HOLD}, asset_class="index")
    assert "grok" not in asked
    for cls in ("crypto", "memecoin"):
        out, asked = run({"deepseek": Vote.BUY, "grok": Vote.BUY}, asset_class=cls, rule=0)
        assert "grok" in asked and "gpt" not in asked and "claude" in asked
        assert out["net"] == 1 and out["review"] == "redus"           # Claude HOLD: jumătate de poziție


def test_claude_is_asked_only_for_a_full_position_and_can_block_or_halve_it():
    out, asked = run({"deepseek": Vote.BUY, "gpt": Vote.BUY, "claude": Vote.BUY})
    assert "claude" in asked and out["net"] == 2 and out["review"] == "confirmat"
    out, _ = run({"deepseek": Vote.BUY, "gpt": Vote.BUY, "claude": Vote.SELL})
    assert out["net"] == 0 and out["review"] == "blocat" and out["decision"].vote == Vote.HOLD
    out, _ = run({"deepseek": Vote.BUY, "gpt": Vote.BUY, "claude": Vote.HOLD})
    assert out["net"] == 1 and out["review"] == "redus"
    _, asked = run({"deepseek": Vote.BUY, "gpt": Vote.HOLD})
    assert "claude" not in asked


def test_review_rules():
    assert cc.review(3, Vote.SELL) == (0, "blocat")
    assert cc.review(-2, Vote.BUY) == (0, "blocat")
    assert cc.review(-2, Vote.HOLD) == (-1, "redus")
    assert cc.review(2, Vote.BUY) == (2, "confirmat")
    assert cc.review(0, Vote.SELL) == (0, None)


@pytest.fixture
def series(tmp_path):
    write_markets(tmp_path, ["SP500", "BITCOIN"], days=800)
    return {m: load_csv(tmp_path / f"{m}.csv")[:700] for m in ("SP500", "BITCOIN")}


def test_daily_run_in_cascade_mode_records_net_roles_and_feeds_the_account_signal(tmp_path, series):
    registry = DecisionRegistry(tmp_path / "r.sqlite")
    now = series["SP500"][-1].open_time + timedelta(days=1)
    calls = []
    g = gateway({"deepseek": Vote.SELL, "gpt": Vote.SELL, "grok": Vote.SELL, "claude": Vote.SELL,
                 "gemini": Vote.BUY}, calls)
    report = cd.run_markets(series, ("SP500", "BITCOIN"), g, registry, now, Decimal("0.6"),
                            sleep=lambda _: None, cascade=True)
    day = now.date().isoformat()
    for m in report["markets"]:
        meta = registry.meta(f"{day}:{m['market']}")
        assert meta["council_mode"] == "cascade" and meta["net"] == m["net"]
        assert set(meta["roles"]) == set(AGENTS)
    signals = build_signals(registry, ["SP500", "BITCOIN"], day)["signals"]
    bitcoin = next(m for m in report["markets"] if m["market"] == "BITCOIN")
    assert bitcoin["net"] <= -1 and signals["BITCOIN"] < 0              # Gemini (BUY) nu contează
    sp500 = next(m for m in report["markets"] if m["market"] == "SP500")
    assert sp500["agents"]["grok"]["status"] == "neintrebat"           # Grok doar pe crypto
    assert "neîntrebat (cascadă)" in cd.render(report)


def test_cli_accepts_the_council_mode(tmp_path):
    write_markets(tmp_path, ["SP500"], days=400)
    code = cd.main(["--data-dir", str(tmp_path), "--registry", str(tmp_path / "r.sqlite"),
                    "--markets", "SP500", "--council", "cascade", "--report", str(tmp_path / "r.md")])
    assert code == 0 and (tmp_path / "r.md").exists()
