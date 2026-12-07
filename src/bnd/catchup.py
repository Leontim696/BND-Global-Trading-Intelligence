"""Plasă de siguranță pentru rulările zilnice pe care GitHub nu le mai pornește la timp (16.11.2026).

Din 12.11 programatorul GitHub întârzie cu ore sau sare rulările programate (consiliul pornea pe la 01:20 UTC în loc
de 21:40, rezumatul de dimineață la 12:38 în loc de 04:05). Bucla de prețuri rulează sigur o dată pe oră; la fiecare
ciclu întreabă acest modul ce rulări zilnice au întârziat și le pornește ea (workflow_dispatch). Programele din
fișierele .yml rămân ca rezervă.

Reguli (fixe, fără rețea; bucla dă listele de rulări):
- o rulare zilnică e „întârziată” dacă a trecut ora ei + GRACE și azi (UTC) nu există nicio rulare creată după acea
  oră − EARLY (programată sau manuală, în orice stare; GitHub pornește uneori și mai devreme) — deci nu se pornește
  de două ori;
- conturile pornesc doar după un consiliu reușit azi (aceleași voturi ca la rularea programată);
- consiliul și conturile își păstrează propria protecție la dublare (consiliul nu plătește a doua oară o piață
  decisă azi; ordinele au id-ul zilei).

    python -m src.bnd.catchup --runs-dir out/cu --now 2026-11-16T22:40:00Z
"""

import argparse
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import test_window

# 7.12.2026: cu 30 de minute, bucla orară (pe la :05) prindea consiliul de 21:40 abia la 23:05, iar votul (45–75 de
# minute) se termina după miezul nopții UTC. Cu 20 de minute îl pornește la 22:05.
GRACE = timedelta(minutes=20)
# 3.12.2026: GitHub a pornit consiliul programat la 21:10 UTC (cu 30 de minute ÎNAINTE de 21:40); plasa nu l-a văzut
# și a mai pornit unul la 23:05, care a suprascris raportul zilei. Contează și rulările create cu până la 90 de
# minute înainte de oră (consiliul ignoră oricum rulările programate de dinainte de 20:00 UTC).
EARLY = timedelta(minutes=90)
STATUS_EVERY = timedelta(minutes=90)
# Consiliul și conturile zilnice rulează doar în zilele unui test activ (test_window; din 3.12.2026).

# fișier, ora UTC, de ce depinde (fișier), câmpuri pentru workflow_dispatch, doar până la sfârșitul testului
DAILY = (
    ("consiliu-umbra.yml", "21:40", None, {"mode": "daily"}, True),
    ("cont-unic.yml", "22:25", "consiliu-umbra.yml", {}, True),
    ("cont-control.yml", "22:35", "consiliu-umbra.yml", {}, True),
    ("formatii-ai.yml", "22:50", "consiliu-umbra.yml", {}, True),
    ("dimineata.yml", "04:05", None, {}, False),
    ("health-check.yml", "05:47", None, {}, False),
    ("date-macro.yml", "06:20", None, {}, False),
)


def _time(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def _at(now: datetime, hhmm: str) -> datetime:
    hour, minute = (int(x) for x in hhmm.split(":"))
    return now.replace(hour=hour, minute=minute, second=0, microsecond=0)


def plan(runs: dict, now: datetime) -> list:
    """runs = {fișier: [{createdAt, status, conclusion}, ...]} → [(fișier, câmpuri)] de pornit acum."""
    now = now.astimezone(timezone.utc)
    out = []
    for name, hhmm, dep, fields, test_only in DAILY:
        test = test_window.current(now.date())
        if test_only and test is None:
            continue
        if name == "formatii-ai.yml" and not test.formations:
            continue                                       # cascada: nu toți 5 votează, formațiile nu au sens
        if name not in runs:
            continue                                       # fără listă sigură de rulări nu pornim nimic
        due = _at(now, hhmm)
        if now < due + GRACE:
            continue
        if any(_time(r["createdAt"]) >= due - EARLY for r in runs.get(name, [])):
            continue                                       # a pornit deja azi (programat sau manual)
        if dep:
            dep_due = _at(now, next(h for n, h, *_ in DAILY if n == dep))
            if not any(_time(r["createdAt"]) >= dep_due - EARLY and r.get("status") == "completed"
                       and r.get("conclusion") == "success" for r in runs.get(dep, [])):
                continue                                   # fără consiliu reușit azi, contul așteaptă
        if name == "formatii-ai.yml":
            # 28.11.2026: formațiile citesc voturile „de azi”; pornite la 23:58, au ajuns să ruleze după miezul nopții
            # UTC și au căutat voturile zilei următoare. Ziua voturilor se dă explicit.
            fields = {**fields, "day": now.date().isoformat()}
        out.append((name, fields))
    status = runs.get("status.yml")
    if status is not None and not any(now - _time(r["createdAt"]) < STATUS_EVERY for r in status):
        out.append(("status.yml", {}))
    return out


def files() -> list:
    return [name for name, *_ in DAILY] + ["status.yml"]


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="catchup")
    parser.add_argument("--runs-dir", help="câte un <fișier>.json cu rulările lui (gh run list --json)")
    parser.add_argument("--now", help="ora UTC (implicit acum)")
    parser.add_argument("--list", action="store_true", help="doar fișierele urmărite")
    args = parser.parse_args(argv)
    if args.list:
        print("\n".join(files()))
        return 0
    runs = {}
    for name in files():
        path = Path(args.runs_dir) / f"{name}.json"
        try:
            runs[name] = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue                                       # fără listă sigură nu pornim nimic pentru el
    now = _time(args.now) if args.now else datetime.now(timezone.utc)
    for name, fields in plan(runs, now):
        print(name + "".join(f" -f inputs[{k}]={v}" for k, v in fields.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
