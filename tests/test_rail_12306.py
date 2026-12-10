from datetime import date

import pytest

from app.mcp_core.adapters.rail import Rail12306Adapter
from app.mcp_core.reliability import ResilientExecutor


class TicketTool:
    name = "query_tickets"

    def __init__(self):
        self.payload = None

    async def ainvoke(self, payload):
        self.payload = payload
        return {"trains": [
            {"train_code": "G101", "departure_time": "08:00", "arrival_time": "12:30", "duration": "4小时30分", "second_class_price": "553"},
            {"train_code": "G103", "start_time": "09:00", "arrive_time": "13:20", "ze_price": "499"},
            {"train_code": "D21", "start_time": "10:00", "arrive_time": "16:00"},
            {"train_code": "G105", "start_time": "11:00", "arrive_time": "15:00"},
        ]}


class Manager:
    def __init__(self, tools):
        self.tools = tools

    async def get_allowed_tools(self, providers):
        assert providers == {"rail_12306"}
        return self.tools


@pytest.mark.asyncio
async def test_adapter_parses_top_three_train_evidence(monkeypatch):
    from app.mcp_core.adapters import rail

    monkeypatch.setattr(rail.settings, "mcp_12306_url", "http://12306-mcp")
    tool = TicketTool()
    adapter = Rail12306Adapter(manager=Manager([tool]), executor=ResilientExecutor(max_retries=0))

    evidence, summary = await adapter.query("北京", "上海", date(2026, 12, 20))

    assert len(evidence) == 3
    assert evidence[0].metadata["train_code"] == "G101"
    assert "¥553" in evidence[0].content
    assert "G101" in summary and "G103" in summary and "D21" in summary
    assert "G105" not in summary
    assert tool.payload == {"origin": "北京", "destination": "上海", "date": "2026-12-20"}


@pytest.mark.asyncio
async def test_adapter_returns_empty_when_unconfigured_or_mcp_fails(monkeypatch):
    from app.mcp_core.adapters import rail

    monkeypatch.setattr(rail.settings, "mcp_12306_url", "")
    assert await Rail12306Adapter(manager=Manager([])).query("北京", "上海", "2026-12-20") == ([], "")

    monkeypatch.setattr(rail.settings, "mcp_12306_url", "http://12306-mcp")

    class BrokenManager:
        async def get_allowed_tools(self, providers):
            raise RuntimeError("offline")

    adapter = Rail12306Adapter(manager=BrokenManager(), executor=ResilientExecutor(max_retries=0))
    assert await adapter.query("北京", "上海", "2026-12-20") == ([], "")
