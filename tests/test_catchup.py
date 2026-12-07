"""Plasa de siguranță pentru rulările zilnice întârziate de GitHub (16.11.2026)."""
from datetime import datetime, timezone
from pathlib import Path

from src.bnd import catchup as cu


def at(text):
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


def run(created, status="completed", conclusion="success"):
    return {"createdAt": created, "status": status, "conclusion": conclusion}


EMPTY = {name: [] for name in cu.files()}


def names(out):
    return [n for n, _ in out]


def test_council_is_started_after_its_time_plus_grace_and_only_once():
    assert "consiliu-umbra.yml" not in names(cu.plan(EMPTY, at("2026-11-16T21:55:00")))
    out = cu.plan(EMPTY, at("2026-11-16T22:05:00"))
    assert ("consiliu-umbra.yml", {"mode": "daily"}) in out
    runs = dict(EMPTY, **{"consiliu-umbra.yml": [run("2026-11-16T22:41:00Z", "in_progress", None)]})
    assert "consiliu-umbra.yml" not in names(cu.plan(runs, at("2026-11-16T23:40:00")))


def test_an_early_scheduled_run_counts_and_nothing_starts_twice():
    # 3.12.2026: consiliul programat a pornit la 21:10 (ora lui e 21:40), conturile la 21:54 (ora lor e 22:25+).
    runs = dict(EMPTY, **{"consiliu-umbra.yml": [run("2026-12-03T21:10:34Z")],
                          "cont-unic.yml": [run("2026-12-03T21:54:17Z")],
                          "cont-control.yml": [run("2026-12-03T21:54:19Z")]})
    out = names(cu.plan(runs, at("2026-12-03T23:04:00")))
    assert not {"consiliu-umbra.yml", "cont-unic.yml", "cont-control.yml"} & set(out)
    # o rulare de la 19:30 (ignorată de consiliu, înainte de 20:00) nu contează
    runs = dict(EMPTY, **{"consiliu-umbra.yml": [run("2026-12-03T19:30:00Z")]})
    assert "consiliu-umbra.yml" in names(cu.plan(runs, at("2026-12-03T23:04:00")))


def test_a_run_from_last_night_does_not_count_for_today():
    runs = dict(EMPTY, **{"consiliu-umbra.yml": [run("2026-11-16T01:20:00Z")]})
    assert "consiliu-umbra.yml" in names(cu.plan(runs, at("2026-11-16T22:40:00")))


def test_accounts_wait_for_a_successful_council_today():
    late = at("2026-11-16T23:40:00")
    assert "cont-unic.yml" not in names(cu.plan(EMPTY, late))
    failed = dict(EMPTY, **{"consiliu-umbra.yml": [run("2026-11-16T22:41:00Z", conclusion="failure")]})
    assert "cont-unic.yml" not in names(cu.plan(failed, late))
    ok = dict(EMPTY, **{"consiliu-umbra.yml": [run("2026-11-16T22:41:00Z")]})
    out = names(cu.plan(ok, late))
    assert {"cont-unic.yml", "cont-control.yml", "formatii-ai.yml"} <= set(out)


def test_missing_run_list_never_triggers_a_start():
    runs = {k: v for k, v in EMPTY.items() if k != "consiliu-umbra.yml"}
    assert "consiliu-umbra.yml" not in names(cu.plan(runs, at("2026-11-16T22:40:00")))


def test_morning_jobs_and_status():
    out = names(cu.plan(EMPTY, at("2026-11-16T07:00:00")))
    assert {"dimineata.yml", "health-check.yml", "date-macro.yml", "status.yml"} <= set(out)
    recent = dict(EMPTY, **{"status.yml": [run("2026-11-16T06:10:00Z")]})
    assert "status.yml" not in names(cu.plan(recent, at("2026-11-16T07:00:00")))


def test_test_only_jobs_stop_after_30_november():
    out = names(cu.plan(EMPTY, at("2026-12-01T23:50:00")))
    assert "consiliu-umbra.yml" not in out and "cont-unic.yml" not in out


def test_cli_prints_dispatch_fields(tmp_path, capsys):
    for name in cu.files():
        (tmp_path / f"{name}.json").write_text("[]", encoding="utf-8")
    assert cu.main(["--runs-dir", str(tmp_path), "--now", "2026-11-16T22:40:00Z"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert "consiliu-umbra.yml -f inputs[mode]=daily" in lines


def test_workflows_wire_the_safety_net():
    loop = Path(".github/workflows/preturi-live.yml").read_text(encoding="utf-8")
    assert "py -m src.bnd.catchup --runs-dir out/cu" in loop and "py -m src.bnd.catchup --list" in loop
    council = Path(".github/workflows/consiliu-umbra.yml").read_text(encoding="utf-8")
    assert "options: [mock, live, daily]" in council
    assert '[ "$EVENT" = schedule ] || [ "$MODE_INPUT" = daily ]' in council
    assert '[ "$EVENT" = schedule ] && [ "$(date -u +%H)" -lt 20 ]' in council
    for name in cu.files():
        assert "workflow_dispatch:" in Path(".github/workflows/" + name).read_text(encoding="utf-8"), name


def test_late_account_schedules_are_skipped():
    # 17.11.2026: programul de 22:25 UTC a pornit contul unic abia la 04:37 UTC a doua zi.
    for name in ("cont-unic.yml", "cont-control.yml", "formatii-ai.yml"):
        text = Path(".github/workflows/" + name).read_text(encoding="utf-8")
        assert '[ "$EVENT" = schedule ] && [ "$(date -u +%H)" -lt 20 ]' in text, name
        assert "needs: gate" in text and "if: needs.gate.outputs.run == 'true'" in text, name


def test_formations_get_the_votes_day_explicitly():
    # 28.11.2026: pornite la 23:58, formațiile au rulat după miezul nopții și au căutat voturile zilei următoare.
    ok = dict(EMPTY, **{"consiliu-umbra.yml": [run("2026-11-27T22:58:00Z")]})
    out = dict(cu.plan(ok, at("2026-11-27T23:58:00")))
    assert out["formatii-ai.yml"] == {"day": "2026-11-27"}
    assert out["cont-unic.yml"] == {}


def test_daily_council_starts_the_accounts_right_after_its_votes():
    council = Path(".github/workflows/consiliu-umbra.yml").read_text(encoding="utf-8")
    job = council.split("\n  conturi:\n", 1)[1]
    assert "needs: [council, publish]" in job
    assert "needs.council.outputs.live == 'true' && needs.council.outputs.daily == 'true'" in job
    assert "needs.publish.result == 'success'" in job
    assert "actions: write" in job and "contents: write" not in job
    assert "for wf in cont-unic.yml cont-control.yml; do" in job and 'workflows/$wf/dispatches' in job
    assert "workflows/formatii-ai.yml/dispatches" in job
    assert '-f "inputs[day]=$DAY"' in job
    assert 'echo "daily=$daily"; echo "day=$(date -u +%Y-%m-%d)"' in council


def test_a_second_council_run_does_not_overwrite_the_days_report():
    council = Path(".github/workflows/consiliu-umbra.yml").read_text(encoding="utf-8")
    check = 'all(.markets[]; .status == "deja_facut")'
    assert council.count(check) == 2 and 'if [ "$fresh" = true ]; then' in council


def test_a_vote_that_ends_after_midnight_keeps_its_day():
    # 7.12.2026: votul din 6.12 (pornit 23:07 UTC) s-a terminat la 00:20; rapoartele au primit data 7.12, iar contul unic
    # a căutat voturile din 7.12, nu le-a găsit și a mers doar pe reguli. Ziua se ia de la pornirea votului.
    council = Path(".github/workflows/consiliu-umbra.yml").read_text(encoding="utf-8")
    publish = council.split("\n  publish:\n", 1)[1].split("\n  conturi:\n", 1)[0]
    assert "DAY: ${{ needs.council.outputs.day }}" in publish and 'day="${DAY:-$(date -u +%Y-%m-%d)}"' in publish
    job = council.split("\n  conturi:\n", 1)[1]
    assert 'workflows/$wf/dispatches" -f ref=main -f "inputs[day]=$DAY"' in job
    for name in ("cont-unic", "cont-control"):
        wf = Path(f".github/workflows/{name}.yml").read_text(encoding="utf-8")
        assert "      day:\n" in wf and 'day="${DAY_INPUT:-$(date -u +%Y-%m-%d)}"' in wf
        assert '[[ "$DAY_INPUT" =~ ^[0-9]{4}-[0-9]{2}-[0-9]{2}$ ]] || DAY_INPUT=""' in wf
    unic = Path(".github/workflows/cont-unic.yml").read_text(encoding="utf-8")
    assert '${DAY_INPUT:+--day "$DAY_INPUT"} --out state/semnale.json' in unic
