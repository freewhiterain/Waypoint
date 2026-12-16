"""Parse explicit local arrival and return times from a travel request."""

import re
import unicodedata

_DIGITS = "零一二三四五六七八九"
_NUM = rf"(?:[0-9]{{1,2}}|[一二三四五]?十[一二三四五六七八九]?|零?[{_DIGITS}])"
_PERIOD = r"凌晨|清晨|早上|上午|中午|午后|下午|傍晚|晚上|夜里|早|晚"
_CLOCK = re.compile(
    rf"(?<![\d{_DIGITS}十.])(?<!\d:)(?:(?P<period>{_PERIOD})\s*)?(?P<h>{_NUM})"
    rf"(?:\s*:(?P<mm>[0-9]{{2}})|点(?:钟|(?P<part>半|一刻|三刻)|(?P<m>{_NUM})分?)?)"
    rf"(?![\d{_DIGITS}十:分])"
)
_ARRIVE = r"到达|抵达|落地|到站"
_LEAVE = r"离开|离城|返程|回程|返航|回家"
_CHANGE = r"改为|改成|改到|调整为|提前到|推迟到"
_BEFORE = re.compile(
    rf"(?P<verb>{_ARRIVE}|{_LEAVE})(?P<place>[\u4e00-\u9fff]{{2,6}}?(?=时间|是|为))?"
    rf"(?:时间)?\s*(?:{_CHANGE}|预计|定在|是|为|在|:)?\s*$"
)
_AFTER = re.compile(
    r"\s*(?:左右|前后)?\s*(?:从[\u4e00-\u9fff]{1,6}?(?=返程|回程))?"
    rf"(?P<verb>{_ARRIVE}|{_LEAVE}|到)"
)
_ACTIVITY = re.compile(
    r"^(?!后|再|就)[\u4e00-\u9fff]{0,7}?"
    r"(?:酒店|民宿|餐厅|饭店|公园|景区|博物馆|广场|景点|乐园|西湖|寺|塔|古镇|公司|家(?=\W|$))"
)
_RANGE_END = re.compile(r"\s*(?:或|或者|还是|到|至|-|~)\s*" + _CLOCK.pattern)


def _number(value: str) -> int:
    if value.isdigit():
        return int(value)
    tens, sep, units = value.partition("十")
    if sep:
        return 10 * _DIGITS.index(tens or "一") + _DIGITS.index(units or "零")
    return _DIGITS.index(value[-1])


def _clock_value(match: re.Match[str]) -> str | None:
    hour = _number(match["h"])
    minute = {"半": 30, "一刻": 15, "三刻": 45}.get(match["part"])
    if minute is None:
        minute = _number(match["mm"] or match["m"] or "0")
    if hour > 23 or minute > 59:
        return None
    period = match["period"]
    if period in ("下午", "午后", "傍晚", "晚上", "夜里", "晚") and hour < 12:
        hour += 12
    elif period == "中午" and hour in (1, 2):
        hour += 12
    elif period in ("凌晨", "清晨", "早上", "上午", "早") and hour > 12:
        return None
    elif period in ("凌晨", "夜里", "晚上", "晚") and hour == 12:
        hour = 0
    return f"{hour:02d}:{minute:02d}"


def extract_trip_times(text: str) -> dict[str, str]:
    """Only return stated boundaries. A later explicit correction takes precedence."""
    text = unicodedata.normalize("NFKC", text).replace("两", "二").replace("〇", "零")
    times = {}
    last_end = 0
    for clock in _CLOCK.finditer(text):
        value = _clock_value(clock)
        left = text[max(last_end, clock.start() - 24) : clock.start()]
        right = text[clock.end() : clock.end() + 32]
        in_range = last_end and left.strip() in ("到", "至", "-", "~")
        last_end = clock.end()
        if not value or in_range or re.search(r"(?:或|或者|还是|不要|不是|别)\s*$", left):
            continue
        if _RANGE_END.match(right):
            continue
        before = _BEFORE.search(left)
        after = _AFTER.match(right)
        if before:
            verb, place = before["verb"], before["place"] or ""
        elif after:
            verb, place = after["verb"], right[after.end() :].lstrip()
            # Don't reuse 抵达 in 10点抵达下午5点离开, except for edits like 5点离开改成7点.
            if not re.match(_CHANGE, place):
                last_end += after.end()
        else:
            continue
        if _ACTIVITY.match(place):
            continue
        key = "departure_time" if re.fullmatch(_LEAVE, verb) else "arrival_time"
        times[key] = value
    return times
