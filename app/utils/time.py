from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def shanghai_today() -> date:
    try:
        zone = ZoneInfo("Asia/Shanghai")
    except ZoneInfoNotFoundError:
        zone = timezone(timedelta(hours=8))
    return datetime.now(timezone.utc).astimezone(zone).date()
