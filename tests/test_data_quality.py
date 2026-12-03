"""Calitatea prețurilor înainte de vot: vechime pe zile de tranzacționare, preț înghețat, salt suspect."""

from datetime import date, datetime, timedelta, timezone

from src.bnd import data_quality as dq
from src.bnd.market_data import Candle


def series(last: date, n=30, step=1.0, closes=None):
    out = []
    for i in range(n):
        day = last - timedelta(days=n - 1 - i)
        close = closes[i] if closes else 100 + step * i
        out.append(Candle(datetime(day.year, day.month, day.day, tzinfo=timezone.utc), close, close, close,
                          close, 1.0))
    return out


NOW = datetime(2026, 12, 7, 6, tzinfo=timezone.utc)            # luni dimineață


def test_a_friday_close_is_fresh_on_monday_for_stocks_but_stale_for_crypto():
    friday = date(2026, 12, 4)
    assert dq.check("SP500", "index", series(friday), NOW).ok
    stale = dq.check("BITCOIN", "crypto", series(friday), NOW)
    assert not stale.ok and "2 zile de tranzacționare" in stale.reason()


def test_us_holidays_do_not_count_as_missing_sessions():
    # Joi 26.11.2026 e Thanksgiving: miercuri seara → vineri dimineață nu lipsește nimic.
    assert dq.missed_sessions("us", date(2026, 11, 25), date(2026, 11, 27)) == 0
    assert dq.missed_sessions("forex", date(2026, 11, 25), date(2026, 11, 27)) == 1


def test_a_long_dead_feed_is_always_stale():
    q = dq.check("GOLD", "commodity", series(date(2026, 11, 20)), NOW)
    assert not q.ok and "17 zile" in q.reason()


def test_frozen_and_jumping_prices_are_blocked():
    frozen = series(date(2026, 12, 6), closes=[100.0] * 25 + [101.0] * 5)
    assert "înghețat" in dq.check("ETHEREUM", "crypto", frozen, NOW).reason()
    jump = series(date(2026, 12, 4), closes=[100.0 + i for i in range(29)] + [300.0])
    assert "salt suspect" in dq.check("SP500", "index", jump, NOW).reason()
    # O monedă meme care se dublează într-o zi e plauzibilă.
    meme = series(date(2026, 12, 6), closes=[1.0 + i / 100 for i in range(29)] + [2.6])
    assert dq.check("PEPE", "memecoin", meme, NOW).ok


def test_summary_lists_skipped_markets_with_reasons():
    s = dq.summary([{"market": "A", "status": "ok"}, {"market": "B", "status": "date_insuficiente", "error": "x"}])
    assert s == {"skipped": 1, "markets": {"B": "x"}}
