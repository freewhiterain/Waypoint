"""只读 12306 MCP 适配器。上游不可用时返回空结果，不能阻断行程规划。"""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timezone
from typing import Any

from app.config import settings
from app.mcp_core.reliability import ResilientExecutor
from app.schemas.planning import Evidence
from app.utils.logger import app_logger

_TOOLS = {"get-tickets", "query_tickets"}


def _tool_payload(
    tool: Any, origin: str, destination: str, travel_date: str,
    station_codes: dict[str, str] | None = None,
) -> dict[str, Any]:
    station_codes = station_codes or {}
    from_code, to_code = station_codes.get(origin, origin), station_codes.get(destination, destination)
    fields = getattr(tool, "args", None)
    fields = fields if isinstance(fields, dict) else {}
    values = {
        "origin": origin, "from": from_code, "fromcity": origin, "fromstation": from_code,
        "fromstationcode": from_code, "departurecity": origin, "departurestation": from_code,
        "departurestationcode": from_code,
        "destination": destination, "to": to_code, "tocity": destination,
        "tostation": to_code, "tostationcode": to_code, "arrivalcity": destination, "arrivalstation": to_code,
        "arrivalstationcode": to_code,
        "date": travel_date, "departuredate": travel_date, "traveldate": travel_date,
        "traindate": travel_date, "datestr": travel_date,
    }
    payload = {key: values[re.sub(r"[_\-]", "", key).lower()]
               for key in fields if re.sub(r"[_\-]", "", key).lower() in values}
    if payload:
        return payload
    if getattr(tool, "name", "") == "get-tickets":
        return {"fromStation": from_code, "toStation": to_code, "date": travel_date}
    return {"origin": origin, "destination": destination, "date": travel_date}


def _decode(value: Any) -> Any:
    if hasattr(value, "content"):
        value = value.content
    if isinstance(value, list):
        texts = [item.get("text", "") for item in value if isinstance(item, dict) and item.get("type") == "text"]
        if texts:
            return _decode("\n".join(texts))
        return value
    if isinstance(value, str):
        text = value.strip()
        try:
            return json.loads(text)
        except (TypeError, ValueError):
            return value
    return value


def _rows(value: Any) -> list[dict[str, Any]]:
    value = _decode(value)
    if isinstance(value, list):
        return [row for row in value if isinstance(row, dict)]
    if not isinstance(value, dict):
        return []
    for key in ("trains", "tickets", "data", "results", "result", "list", "rows"):
        nested = value.get(key)
        if isinstance(nested, (list, dict)):
            found = _rows(nested)
            if found:
                return found
    # 常见 MCP 包装会把车次字段平铺在 data 里的某一层。
    if any(key in value for key in ("train_code", "station_train_code", "trainCode", "train_no")):
        return [value]
    return []


def _station_code(value: Any, city: str) -> str | None:
    value = _decode(value)
    if isinstance(value, dict):
        direct = value.get(city)
        if isinstance(direct, str) and re.fullmatch(r"[A-Z]{3}", direct.strip(), re.I):
            return direct.strip().upper()
        name = _first(value, "city", "name", "station_name", "stationName", "station")
        code = _first(value, "station_code", "stationCode", "code", "telecode")
        if city in name and re.fullmatch(r"[A-Z]{3}", code, re.I):
            return code.upper()
        for nested in value.values():
            found = _station_code(nested, city)
            if found:
                return found
    elif isinstance(value, list):
        for nested in value:
            found = _station_code(nested, city)
            if found:
                return found
    elif isinstance(value, str):
        match = re.search(rf"{re.escape(city)}[^A-Z]{{0,12}}([A-Z]{{3}})\b", value, re.I)
        if match:
            return match.group(1).upper()
    return None


async def _call_tool(tool: Any, payload: dict[str, Any]) -> Any:
    method = getattr(tool, "ainvoke", None) or getattr(tool, "arun", None)
    if method is None:
        return tool.invoke(payload)
    return await method(payload)


def _first(row: dict[str, Any], *keys: str) -> str:
    for key in keys:
        value = row.get(key)
        if value not in (None, ""):
            return str(value).strip()
    return ""


def _train_code(row: dict[str, Any]) -> str:
    return _first(row, "train_code", "station_train_code", "trainCode", "train_no", "trainNumber", "train")


def _fare(row: dict[str, Any]) -> str:
    value = _first(row, "second_class_price", "secondClassPrice", "second_class", "ze_price", "二等座")
    if not value:
        prices = row.get("prices") or row.get("seat_prices")
        if isinstance(prices, dict):
            value = str(prices.get("二等座") or prices.get("second_class") or "")
    if value and not any(char in value for char in "¥￥元"):
        value = f"¥{value}"
    return value


class Rail12306Adapter:
    """查询最多三趟车次，保存简短摘要和逐车次 Evidence。"""

    def __init__(self, *, manager: Any | None = None, executor: ResilientExecutor | None = None):
        self.manager = manager
        self.executor = executor or ResilientExecutor(
            timeout_seconds=settings.external_timeout_seconds,
            max_retries=settings.external_max_retries,
        )

    async def _invoke(self, origin: str, destination: str, travel_date: str) -> Any:
        if self.manager is None:
            from app.mcp_core.client import get_mcp_client

            manager = await get_mcp_client()
        else:
            manager = self.manager
        tools = await manager.get_allowed_tools({"rail_12306"})
        tool = next((item for name in ("query_tickets", "get-tickets")
                     for item in tools if getattr(item, "name", None) == name), None)
        if tool is None:
            return []
        station_codes: dict[str, str] = {}
        fields = getattr(tool, "args", {})
        needs_station_codes = getattr(tool, "name", "") == "get-tickets" or (
            isinstance(fields, dict) and any("code" in str(name).lower() for name in fields)
        )
        if needs_station_codes:
            station_tool = next((item for item in tools if getattr(item, "name", None) == "get-station-code-of-citys"), None)
            if station_tool is not None:
                for payload in (
                    {"citys": f"{origin},{destination}"},
                    {"citys": [origin, destination]},
                    {"cities": [origin, destination]},
                ):
                    try:
                        lookup = await _call_tool(station_tool, payload)
                        for city in (origin, destination):
                            code = _station_code(lookup, city)
                            if code:
                                station_codes[city] = code
                        if len(station_codes) == 2:
                            break
                    except Exception:
                        continue
        return await _call_tool(tool, _tool_payload(tool, origin, destination, travel_date, station_codes))

    async def query(self, origin: str, destination: str, departure_date: date | str) -> tuple[list[Evidence], str]:
        if not settings.mcp_12306_url.strip() or not origin.strip() or not destination.strip():
            return [], ""
        travel_date = departure_date.isoformat() if isinstance(departure_date, date) else str(departure_date)
        try:
            response = await self.executor.execute(
                f"12306:{origin}:{destination}:{travel_date}",
                lambda: self._invoke(origin, destination, travel_date),
                ttl_seconds=300,
            )
            trains = _rows(response)
            evidence: list[Evidence] = []
            labels: list[str] = []
            now = datetime.now(timezone.utc)
            for row in trains:
                code = _train_code(row)
                if not code:
                    continue
                depart = _first(row, "departure_time", "start_time", "startTime", "from_time", "出发时间")
                arrive = _first(row, "arrival_time", "arrive_time", "arriveTime", "to_time", "到达时间")
                duration = _first(row, "duration", "duration_text", "lishi", "耗时")
                fare = _fare(row)
                route = f"{code} {depart or '时间待确认'}→{arrive or '时间待确认'}"
                details = [detail for detail in (duration, f"二等座参考价 {fare}" if fare else "") if detail]
                content = f"12306 {travel_date} {origin}→{destination}：{route}"
                if details:
                    content += f"（{'，'.join(details)}）"
                evidence.append(Evidence(
                    content=content,
                    source="12306 MCP 车次查询",
                    source_url="https://www.12306.cn/",
                    retrieved_at=now,
                    confidence=0.95,
                    metadata={"provider": "rail_12306", "origin": origin, "destination": destination,
                              "departure_date": travel_date, "train_code": code, "raw": row},
                ))
                labels.append(route + (f"，二等座约 {fare}" if fare else "") + (f"，{duration}" if duration else ""))
                if len(evidence) == 3:
                    break
            if not evidence:
                return [], ""
            return evidence, f"12306 参考车次：{'；'.join(labels)}。"
        except Exception as exc:
            app_logger.warning(f"12306 查询不可用，保留规划兜底提示: {type(exc).__name__}")
            return [], ""
