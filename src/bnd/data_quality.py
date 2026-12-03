"""Calitatea și vechimea prețurilor înainte de vot (pasul 2 din planul versiunii următoare).

Un vot pe prețuri greșite costă bani AI și poate deschide o poziție pe nimic. Verificările sunt deterministe și
gratuite; o piață care nu le trece e sărită cu motivul scris (nu se votează, nu se plătește), restul merg.

- **vechime pe zile de tranzacționare**: se numără sesiunile pierdute între ultima lumânare și azi, cu programul
  burselor din ``calendars`` (weekendul și sărbătorile bursei americane nu contează ca întârziere);
- **preț înghețat**: ultimele 5 închideri identice (feed oprit care repetă ultima valoare);
- **salt suspect**: ultima închidere diferă de cea dinainte peste pragul clasei (eroare de date, split neajustat);
- **prag absolut**: peste 5 zile calendaristice, oricare ar fi programul (piață delistată).
"""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from .calendars import SESSIONS, session_of

MAX_CALENDAR_DAYS = 5
FROZEN_CANDLES = 5
# Sesiuni pierdute acceptate: crypto are lumânarea de ieri; bursele non-SUA nu au sărbătorile în calendar.
MAX_MISSED = {"crypto": 1, "forex": 1, "us": 1}
MAX_MISSED_OTHER = 2
# Variația maximă credibilă de la o zi la alta, pe clasă (fracție).
MAX_JUMP = {"index": 0.2, "forex": 0.2, "bond": 0.2, "commodity": 0.35, "stock": 0.6, "armament": 0.6,
            "crypto": 1.0, "memecoin": 3.0}
DEFAULT_JUMP = 0.6
CRYPTO_CLASSES = ("crypto", "memecoin")


@dataclass
class Quality:
    ok: bool
    issues: list = field(default_factory=list)
    missed_sessions: int = 0
    age_days: int = 0

    def reason(self) -> str:
        return "; ".join(self.issues)


def _trades(session: str, day: date) -> bool:
    if session == "crypto":
        return True
    if session == "forex":
        return day.weekday() < 5
    holidays = SESSIONS[session][3]
    return day.weekday() < 5 and day not in holidays


def missed_sessions(session: str, last: date, today: date) -> int:
    """Zilele de tranzacționare strict între ultima lumânare și azi (lumânarea de azi nu e încă închisă)."""
    day, missed = last + timedelta(days=1), 0
    while day < today:
        missed += _trades(session, day)
        day += timedelta(days=1)
    return missed


def check(market: str, asset_class: str, candles, now: datetime) -> Quality:
    if not candles:
        return Quality(False, ["nicio lumânare"])
    session = session_of(market, "crypto" if asset_class in CRYPTO_CLASSES else asset_class)
    last = candles[-1].open_time.date()
    age = (now.date() - last).days
    missed = missed_sessions(session, last, now.date())
    issues = []
    if age > MAX_CALENDAR_DAYS:
        issues.append(f"ultima lumânare e din {last} ({age} zile)")
    elif missed > MAX_MISSED.get(session, MAX_MISSED_OTHER):
        issues.append(f"ultima lumânare e din {last} ({missed} zile de tranzacționare lipsă)")
    closes = [c.close for c in candles[-FROZEN_CANDLES:]]
    if len(closes) == FROZEN_CANDLES and len(set(closes)) == 1:
        issues.append(f"preț înghețat: ultimele {FROZEN_CANDLES} închideri sunt identice ({closes[-1]})")
    if len(candles) > 1 and candles[-2].close > 0:
        jump = abs(candles[-1].close / candles[-2].close - 1)
        limit = MAX_JUMP.get(asset_class, DEFAULT_JUMP)
        if jump > limit:
            issues.append(f"salt suspect de {100 * jump:.0f}% față de ziua anterioară (pragul clasei: "
                          f"{100 * limit:.0f}%)")
    return Quality(not issues, issues, missed, age)


def summary(results) -> dict:
    """Câte piețe au fost sărite pentru date și de ce (pentru raport și notificare)."""
    skipped = [r for r in results if r.get("status") == "date_insuficiente"]
    return {"skipped": len(skipped), "markets": {r["market"]: r.get("error", "") for r in skipped}}
