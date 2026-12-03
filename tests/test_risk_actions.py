"""Acțiuni de risc explicite, simetrice pe long și short."""

import pytest

from src.bnd import crypto_signals, risk_actions as ra


@pytest.mark.parametrize("side", [1, -1])
def test_block_entry_never_opens_flips_or_grows_on_either_side(side):
    a = ra.RiskAction.BLOCK_ENTRY
    assert ra.apply(a, 0.0, side * 0.1) == 0.0                 # fără poziție nouă
    assert ra.apply(a, side * 0.1, -side * 0.1) == 0.0          # întoarcerea devine doar închidere
    assert ra.apply(a, side * 0.1, side * 0.3) == side * 0.1    # nu crește
    assert ra.apply(a, side * 0.1, side * 0.05) == side * 0.05  # poate scădea


@pytest.mark.parametrize("side", [1, -1])
def test_reduce_exposure_halves_and_close_closes(side):
    assert ra.apply("REDUCE_EXPOSURE", side * 0.2, side * 0.3) == pytest.approx(side * 0.1)
    assert ra.apply("REDUCE_EXPOSURE", side * 0.2, side * 0.04) == pytest.approx(side * 0.04)
    assert ra.apply("CLOSE_POSITION", side * 0.2, side * 0.3) == 0.0
    assert ra.apply("ALLOW", side * 0.2, -side * 0.3) == -side * 0.3


def test_the_strictest_restriction_wins_and_unknown_values_do_not_loosen_anything():
    assert ra.combine("BLOCK_ENTRY", "CLOSE_POSITION", "ALLOW") is ra.RiskAction.CLOSE_POSITION
    assert ra.combine("ceva", None) is ra.RiskAction.ALLOW
    assert ra.combine() is ra.RiskAction.ALLOW


def test_apply_all_reports_only_what_changed():
    weights, changed = ra.apply_all({"BTC": "BLOCK_ENTRY", "ETH": "BLOCK_ENTRY", "X": "CLOSE_POSITION"},
                                    {"BTC": 0.0, "ETH": 0.1}, {"BTC": 0.2, "ETH": 0.05, "SOL": 0.1})
    assert weights == {"BTC": 0.0, "ETH": 0.05, "SOL": 0.1}
    assert changed == {"BTC": {"action": "BLOCK_ENTRY", "target": 0.2, "allowed": 0.0}}


def test_a_claude_veto_in_the_cascade_reaches_the_signals_file():
    assert ra.from_review("blocat") is ra.RiskAction.BLOCK_ENTRY and ra.from_review("redus") is ra.RiskAction.ALLOW

    class Registry:
        def meta(self, decision_id):
            return {"2026-12-10:BITCOIN": {"net": 0, "risk_action": "BLOCK_ENTRY"},
                    "2026-12-10:ETHEREUM": {"net": 2, "risk_action": "ALLOW"}}.get(decision_id)

    out = crypto_signals.build_signals(Registry(), ["BITCOIN", "ETHEREUM"], "2026-12-10")
    assert out["actions"] == {"BITCOIN": "BLOCK_ENTRY"} and out["signals"] == {"BITCOIN": 0.0, "ETHEREUM": 1.0}
    plain = crypto_signals.build_signals(Registry(), ["ETHEREUM"], "2026-12-10")
    assert "actions" not in plain                         # fișierul rămâne identic fără restricții
