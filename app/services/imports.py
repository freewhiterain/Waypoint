"""Deterministic-first parsing for pasted travel guides and booking messages."""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from pydantic import BaseModel, Field

from app.config import settings
from app.places.catalog import get_place_catalog

_AD_MARKERS = (
    "商务合作", "品牌合作", "广告", "推广", "薅羊毛", "进群", "加微信", "扫码", "私信领取",
    "点击链接", "优惠券", "限时优惠", "购买链接", "店铺链接", "关注我", "抽奖",
)
_STYLES = {
    "亲子": "亲子", "带娃": "亲子", "历史": "历史人文", "古迹": "历史人文", "博物馆": "历史人文",
    "拍照": "拍照打卡", "摄影": "拍照打卡", "出片": "拍照打卡", "慢游": "慢游", "慢旅行": "慢游",
    "自然": "自然风光", "徒步": "户外徒步", "夜景": "夜景", "夜游": "夜景", "美食": "美食",
    "文艺": "文艺", "购物": "购物", "海边": "海滨", "爬山": "登山",
}
_FOODS = (
    "火锅", "小吃", "小笼包", "生煎", "烧烤", "烤肉", "川菜", "粤菜", "面食", "牛肉面", "海鲜",
    "素食", "咖啡", "甜品", "早茶", "本帮菜", "螺蛳粉", "酸汤鱼", "烤鸭", "串串",
)
_CITIES = (
    "哈尔滨", "齐齐哈尔", "大连", "沈阳", "长春", "吉林", "呼和浩特", "乌鲁木齐", "拉萨", "西宁",
    "银川", "兰州", "西安", "成都", "重庆", "贵阳", "昆明", "大理", "丽江", "南宁", "桂林",
    "海口", "三亚", "广州", "深圳", "珠海", "厦门", "泉州", "福州", "南昌", "长沙", "武汉",
    "郑州", "洛阳", "开封", "济南", "青岛", "烟台", "太原", "大同", "石家庄", "秦皇岛", "天津",
    "北京", "上海", "杭州", "苏州", "南京", "无锡", "宁波", "合肥", "黄山", "扬州", "绍兴",
)
_TIME_RE = re.compile(r"(?<!\d)([01]?\d|2[0-3]):([0-5]\d)(?!\d)")
_TRAIN_RE = re.compile(r"(?<![A-Za-z0-9])([G D C K T Z]\s?\d{1,5})(?!\d)", re.I | re.X)
_FLIGHT_RE = re.compile(r"\b(CA|MU|CZ|HU|3U|MF|ZH|SC|FM|HO|9C|EU|GS|KN|JD|NS|TV)\s?\d{3,4}\b", re.I)


class _GuideExtraction(BaseModel):
    destination: str | None = None
    must_visit: list[str] = Field(default_factory=list)
    food_preferences: list[str] = Field(default_factory=list)
    styles: list[str] = Field(default_factory=list)


class _BookingExtraction(BaseModel):
    origin: str | None = None
    destination: str | None = None
    departure_date: date | None = None
    days: int | None = Field(default=None, ge=1, le=30)
    arrival_time: str | None = None
    departure_time: str | None = None
    hotel_name: str | None = None
    transport_note: str | None = None


def _clean_text(text: str) -> str:
    return "\n".join(
        line.strip() for line in text.splitlines()
        if line.strip() and not any(marker in line for marker in _AD_MARKERS)
    )


def _catalog_destination(text: str, destination: str | None) -> str | None:
    if destination:
        return destination.strip()
    try:
        cities = get_place_catalog().cities()
    except Exception:
        cities = list(_CITIES)
    matches = [city for city in cities if city in text]
    if not matches:
        matches = [city for city in _CITIES if city in text]
    return max(matches, key=len) if matches else None


def _guide_places(text: str, destination: str | None) -> list[str]:
    if not destination:
        return []
    try:
        catalog = get_place_catalog()
        known = catalog.places(destination, "attractions")
    except Exception:
        known = []
    if known:
        return list(dict.fromkeys(record.name for record in known if record.name in text))
    candidates: list[str] = []
    for line in text.splitlines():
        if not re.search(r"必去|打卡|景点|推荐(?:去|看)?|不能错过|值得逛|值得去", line):
            continue
        line = re.sub(r"^[\s#*\-•\d.、]+", "", line)
        line = re.sub(r"(?:必去|打卡|景点|推薦|推荐(?:去|看)?|不能错过|值得逛|值得去)[：:\s]*", "", line)
        for part in re.split(r"[，,。；;：:\n|｜]", line):
            name = re.sub(r"\([^)]*\)|（[^）]*）", "", part).strip(" #*·-— ")
            name = re.sub(r"^(?:必去|打卡|景点|推荐|去看看)\s*", "", name).strip()
            if 2 <= len(name) <= 24 and name != destination and not any(ad in name for ad in _AD_MARKERS):
                candidates.append(name)
    return list(dict.fromkeys(candidates))[:12]


def _guide_preferences(text: str) -> tuple[list[str], list[str]]:
    foods = [item for item in _FOODS if item in text]
    styles: list[str] = []
    for keyword, style in _STYLES.items():
        if keyword in text and style not in styles:
            styles.append(style)
    return foods, styles


async def _llm_extract(text: str, schema: type[BaseModel], instruction: str, llm: Any | None) -> BaseModel | None:
    model = llm
    if model is None and settings.llm_api_key.strip():
        try:
            from app.core.llm import get_llm

            model = get_llm(temperature=0.1)
        except Exception:
            return None
    if model is None:
        return None
    try:
        response = await model.with_structured_output(schema).ainvoke([
            {"role": "system", "content": instruction},
            {"role": "user", "content": text[:12000]},
        ])
        return schema.model_validate(response)
    except Exception:
        return None


async def parse_travel_guide(text: str, destination: str | None = None, llm=None) -> dict[str, Any]:
    """提取攻略里的目的地、景点和偏好；已覆盖城市只返回目录中存在的景点名。"""
    source = _clean_text(text[:12000])
    city = _catalog_destination(source, destination)
    places = _guide_places(source, city)
    foods, styles = _guide_preferences(source)
    extraction = await _llm_extract(
        source,
        _GuideExtraction,
        "从攻略原文提取目的地、原文明确提到的景点、饮食偏好和旅行风格。不要添加原文未出现的信息。",
        llm,
    )
    if isinstance(extraction, _GuideExtraction):
        if not city and extraction.destination and extraction.destination in source:
            city = extraction.destination
        if city:
            try:
                known_names = {record.name for record in get_place_catalog().places(city, "attractions")}
            except Exception:
                known_names = set()
            llm_places = [name for name in extraction.must_visit if name in source]
            if known_names:
                llm_places = [name for name in llm_places if name in known_names]
            places = list(dict.fromkeys([*places, *llm_places]))
        foods = list(dict.fromkeys([*foods, *(item for item in extraction.food_preferences if item in source)]))
        styles = list(dict.fromkeys([*styles, *(item for item in extraction.styles if item in source)]))
    prompt_parts = []
    if city:
        prompt_parts.append(f"请规划{city}旅行")
    if places:
        prompt_parts.append(f"安排这些必去地点：{'、'.join(places)}")
    if foods:
        prompt_parts.append(f"饮食偏好：{'、'.join(foods)}")
    if styles:
        prompt_parts.append(f"旅行风格：{'、'.join(styles)}")
    return {
        "destination": city,
        "must_visit": places,
        "food_preferences": foods,
        "styles": styles,
        "suggested_prompt": "，".join(prompt_parts) + "。请结合实际日期和天数安排。" if prompt_parts else "请根据这份攻略帮我规划旅行：" + source[:300],
    }


def _parse_date(raw: str, year: int | None = None) -> date | None:
    digits = [int(part) for part in re.findall(r"\d+", raw)]
    try:
        if len(digits) >= 3:
            y, month, day = digits[:3]
            if y < 100:
                y += 2000
            return date(y, month, day)
        if len(digits) == 2:
            return date(year or date.today().year, digits[0], digits[1])
    except ValueError:
        return None
    return None


def _dates(text: str) -> list[tuple[int, date]]:
    patterns = [
        r"(?<!\d)(20\d{2})[-/.年](\d{1,2})[-/.月](\d{1,2})日?",
        r"(?<!\d)(\d{1,2})月(\d{1,2})日",
        r"(?<!\d)(\d{1,2})[/-](\d{1,2})(?!\d)",
    ]
    found = []
    for pattern in patterns:
        for match in re.finditer(pattern, text):
            parsed = _parse_date(match.group(0))
            if parsed:
                found.append((match.start(), parsed))
    unique: dict[date, int] = {}
    for position, value in found:
        unique.setdefault(value, position)
    return sorted((position, value) for value, position in unique.items())


def _city_name(station: str) -> str:
    text = station.strip()
    try:
        catalog_cities = get_place_catalog().cities()
    except Exception:
        catalog_cities = []
    matches = [city for city in [*catalog_cities, *_CITIES] if city in text]
    if matches:
        return max(matches, key=len)
    return re.sub(r"(?:南|北|东|西)?(?:火车)?站$", "", text).strip()


def _route(text: str) -> tuple[str | None, str | None, tuple[int, int] | None]:
    pattern = re.compile(r"([\u4e00-\u9fff]{2,16}(?:南|北|东|西)?(?:火车)?站?)\s*(?:->|→|至|到|—|–|-)\s*([\u4e00-\u9fff]{2,16}(?:南|北|东|西)?(?:火车)?站?)")
    match = pattern.search(text)
    if not match:
        return None, None, None
    return _city_name(match.group(1)), _city_name(match.group(2)), match.span()


def _booking_times(text: str, route_span: tuple[int, int] | None) -> tuple[str | None, str | None]:
    matches = list(_TIME_RE.finditer(text))
    if not matches:
        return None, None
    arrivals: list[str] = []
    returns: list[str] = []
    for match in matches:
        context = text[max(0, match.start() - 80):match.start()]
        value = f"{int(match.group(1)):02d}:{match.group(2)}"
        if re.search(r"返程|回程|返航", context):
            returns.append(value)
        elif re.search(r"到达|抵达|到站|落地|arrival", context, re.I):
            arrivals.append(value)
    if route_span and len(matches) >= 2:
        before, after = [match for match in matches if match.start() >= route_span[0]], []
        if len(before) >= 2 and not arrivals:
            arrivals.append(f"{int(before[1].group(1)):02d}:{before[1].group(2)}")
        if len(returns) == 0 and len(matches) >= 4:
            returns.append(f"{int(matches[-2].group(1)):02d}:{matches[-2].group(2)}")
    arrival = arrivals[0] if arrivals else None
    departure = returns[0] if returns else None
    return arrival, departure


def _hotel_name(text: str) -> str | None:
    match = re.search(r"([\u4e00-\u9fffA-Za-z0-9·（）()]{2,40}?(?:酒店|客栈|民宿|宾馆|度假村|Hotel))", text, re.I)
    if not match:
        return None
    return re.sub(r"^(?:已预订|预订成功|入住|酒店名称|酒店)[:：\s]*", "", match.group(1)).strip()


async def parse_booking_confirmation(text: str, llm=None) -> dict[str, Any]:
    """从航班、12306 或酒店确认文本中识别日期、线路、时段和酒店。"""
    source = _clean_text(text[:8000])
    date_matches = _dates(source)
    trip_date = date_matches[0][1] if date_matches else None
    days = 1
    if len(date_matches) >= 2:
        days = max(1, min(30, (date_matches[-1][1] - date_matches[0][1]).days + 1))
    origin, destination, route_span = _route(source)
    arrival_time, departure_time = _booking_times(source, route_span)
    hotel_name = _hotel_name(source)
    train = _TRAIN_RE.search(source)
    flight = _FLIGHT_RE.search(source)
    if train:
        train_code = re.sub(r"\s+", "", train.group(1)).upper()
        transport_note = f"12306 列车 {train_code}"
    elif flight:
        flight_code = re.sub(r"\s+", "", flight.group(0)).upper()
        transport_note = f"航班 {flight_code}"
    elif hotel_name:
        transport_note = "已识别酒店预订信息"
    else:
        transport_note = None
    extraction = await _llm_extract(
        source,
        _BookingExtraction,
        "从确认短信提取明确的出发地、目的地、日期、到达时刻、返程出发时刻、酒店名和交通信息。未提及字段留空，不要推测。",
        llm,
    )
    if isinstance(extraction, _BookingExtraction):
        origin = origin or extraction.origin
        destination = destination or extraction.destination
        trip_date = trip_date or extraction.departure_date
        days = max(days, extraction.days or 1)
        arrival_time = arrival_time or extraction.arrival_time
        departure_time = departure_time or extraction.departure_time
        hotel_name = hotel_name or extraction.hotel_name
        transport_note = transport_note or extraction.transport_note
    date_text = trip_date.isoformat() if trip_date else ""
    prompt = "根据我的订单信息规划行程"
    if origin and destination:
        prompt += f"：从{origin}出发去{destination}"
    if date_text:
        prompt += f"，{date_text}出发，共游玩{days}天"
    if arrival_time:
        prompt += f"，预计{arrival_time}抵达"
    if departure_time:
        prompt += f"，返程{departure_time}出发"
    if hotel_name:
        prompt += f"，已订{hotel_name}"
    if transport_note:
        prompt += f"（{transport_note}）"
    return {
        "origin": origin,
        "destination": destination,
        "departure_date": date_text or None,
        "days": days,
        "arrival_time": arrival_time,
        "departure_time": departure_time,
        "hotel_name": hotel_name,
        "transport_note": transport_note,
        "suggested_prompt": prompt + "，请合理安排到达和离开当天的时间。",
    }
