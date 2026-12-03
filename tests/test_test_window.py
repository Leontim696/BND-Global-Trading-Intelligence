"""Fereastra testelor: un singur loc pentru date; rulările plătite merg doar în zilele unui test activ."""

from datetime import date, datetime, timezone
from pathlib import Path

from src.bnd import catchup, dashboard, morning, test_window as tw

OLD = tw.TESTS[0]


def test_the_old_test_is_31_10_to_30_11_and_nothing_is_active_until_the_new_one_is_dated():
    assert (OLD.start, OLD.end, OLD.days) == (date(2026, 10, 31), date(2026, 11, 30), 30)
    assert tw.current(date(2026, 11, 15)) is OLD
    assert tw.current(date(2026, 12, 2)) is None
    assert tw.gate(date(2026, 12, 2))["active"] == "false"
    assert tw.latest(date(2026, 12, 2)) is OLD


def test_the_cascade_test_is_two_weeks_without_formations_and_with_a_lower_cap(monkeypatch):
    cascade = tw.Window("testul cascadă de 2 săptămâni", date(2026, 12, 5), date(2026, 12, 18),
                        council="cascade", daily_cap="1.50", formations=False)
    monkeypatch.setattr(tw, "TESTS", (OLD, cascade))
    assert cascade.days == 14 and cascade.report_day() == date(2026, 12, 19)
    gate = tw.gate(date(2026, 12, 10))
    assert gate == {"active": "true", "council": "cascade", "daily_cap": "1.50", "formations": "false",
                    "name": "testul cascadă de 2 săptămâni"}
    assert tw.day_number(date(2026, 12, 5)) == 1 and tw.day_number(date(2026, 12, 18)) == 14
    assert tw.current(date(2026, 12, 19)) is None and tw.latest(date(2026, 12, 19)) is cascade
    now = datetime(2026, 12, 10, 23, 0, tzinfo=timezone.utc)
    runs = {name: [] for name in catchup.files()}
    runs["consiliu-umbra.yml"] = [{"createdAt": "2026-12-10T21:41:00Z", "status": "completed",
                                   "conclusion": "success"}]
    planned = [name for name, _ in catchup.plan(runs, now)]
    assert "cont-unic.yml" in planned and "formatii-ai.yml" not in planned
    text = "\n".join(morning.plans(now, {}))
    assert "Ziua 6 din 14 (testul cascadă de 2 săptămâni)" in text and "cascadă" in text
    info = dashboard.test_info(now)
    assert info["days"] == 14 and info["report"] == "2026-12-19" and info["council"] == "cascade"


def test_no_daily_paid_run_is_planned_without_an_active_test():
    now = datetime(2026, 12, 2, 23, 0, tzinfo=timezone.utc)
    runs = {name: [] for name in catchup.files()}
    planned = [name for name, _ in catchup.plan(runs, now)]
    assert not {"consiliu-umbra.yml", "cont-unic.yml", "cont-control.yml", "formatii-ai.yml"} & set(planned)


def test_the_test_end_event_keeps_the_exact_text_already_sent_for_the_old_test():
    events = dashboard.events_from([], None, datetime(2026, 12, 2, tzinfo=timezone.utc))
    assert events == ["Testul de 30 de zile s-a încheiat: raportul final urmează (1.12)"]


def test_workflows_read_the_window_instead_of_a_hardcoded_date():
    root = Path(__file__).resolve().parents[1] / ".github" / "workflows"
    council = (root / "consiliu-umbra.yml").read_text(encoding="utf-8")
    assert "test_window --gate" in council and '"2026-11-30"' not in council
    assert '--council "$COUNCIL"' in council
    for name in ("cont-unic.yml", "cont-control.yml", "formatii-ai.yml"):
        assert "test_window --gate" in (root / name).read_text(encoding="utf-8")
