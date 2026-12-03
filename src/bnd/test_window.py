"""Fereastra testelor: un singur loc pentru datele de început și de sfârșit (înainte erau scrise în 6 fișiere).

Rulările zilnice plătite (consiliul) și conturile pornesc DOAR în zilele unui test activ. Un test nou se
activează completând ``start`` (și ``end``) în ``TESTS``, printr-un PR, după confirmarea proprietarului.
Până atunci ``start`` rămâne ``None`` și nu rulează nimic plătit. Doar bani virtuali.

    python -m src.bnd.test_window --gate [--day 2026-12-05]   # pentru workflow-uri: active=..., council=...
"""

import argparse
import sys
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone


@dataclass(frozen=True)
class Window:
    name: str
    start: date | None
    end: date | None
    council: str = "full"            # „full” = toți 5 pe fiecare piață; „cascade” = council_cascade; „roluri” = council_roles
    daily_cap: str = "3.00"          # plafonul zilnic al consiliului, $
    formations: bool = True          # cele 42 de conturi-umbră (au nevoie de votul tuturor celor 5)
    nominal_days: int | None = None  # cum îi spunem testului („de 30 de zile”); implicit zilele reale

    @property
    def days(self) -> int | None:
        if self.nominal_days:
            return self.nominal_days
        return (self.end - self.start).days + 1 if self.start and self.end else None

    def active(self, day: date) -> bool:
        return bool(self.start and self.end and self.start <= day <= self.end)

    def report_day(self) -> date | None:
        return self.end + timedelta(days=1) if self.end else None


TESTS = (
    Window("testul oficial de 30 de zile", date(2026, 10, 31), date(2026, 11, 30), nominal_days=30),
    # Pornit de proprietar pe 3.12.2026: DeepSeek decide, ceilalți patru au fiecare un rol (config/roluri_ai.json),
    # Tot pe 3.12, proprietarul a cerut să pornească chiar din seara aceea (nu pe 4.12): 3.12–17.12, 15 zile.
    # Se poate opri oricând cu „oprit”: true în config/roluri_ai.json sau BND_COUNCIL_DAILY = off.
    Window("testul DeepSeek + roluri de 2 săptămâni", date(2026, 12, 3), date(2026, 12, 17), council="roluri",
           daily_cap="2.00", formations=False),
)
CASCADE_DAYS = 14


def today() -> date:
    return datetime.now(timezone.utc).date()


def current(day: date | None = None) -> Window | None:
    day = day or today()
    return next((t for t in TESTS if t.active(day)), None)


def latest(day: date | None = None) -> Window:
    """Testul activ sau, altfel, ultimul care a început (pentru texte de tip „testul s-a încheiat”)."""
    day = day or today()
    started = [t for t in TESTS if t.start and t.start <= day]
    return current(day) or (started[-1] if started else TESTS[0])


def day_number(day: date | None = None) -> int | None:
    """Ziua testului activ (1 = prima zi) sau None dacă nu e niciun test activ."""
    day = day or today()
    test = current(day)
    return min((day - test.start).days + 1, test.days) if test else None


def gate(day: date | None = None, roles_config=None) -> dict:
    test = current(day)
    off = {"active": "false", "council": "none", "daily_cap": "0", "formations": "false", "name": ""}
    if test is None:
        return off
    if test.council == "roluri":
        from .council_roles import stopped
        halted, why = stopped(roles_config)
        if halted:                                   # portița: testul se oprește fără să-i schimbi datele
            return {**off, "name": test.name, "stopped": why}
    return {"active": "true", "council": test.council, "daily_cap": test.daily_cap,
            "formations": str(test.formations).lower(), "name": test.name}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="test_window")
    parser.add_argument("--gate", action="store_true")
    parser.add_argument("--day")
    args = parser.parse_args(argv)
    day = date.fromisoformat(args.day) if args.day else None
    for key, value in gate(day).items():
        print(f"{key}={value}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
