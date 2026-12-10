from datetime import date, datetime, timezone

from app.utils import time as shanghai_time


def test_shanghai_today_uses_beijing_date_when_utc_is_still_previous_day(monkeypatch):
    class FixedDatetime:
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 31, 16, 30, tzinfo=timezone.utc)

    monkeypatch.setattr(shanghai_time, "datetime", FixedDatetime)

    assert shanghai_time.shanghai_today() == date(2027, 1, 1)
