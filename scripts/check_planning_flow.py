"""Run two synthetic trips against a local, running WayPoint via HTTP only."""

import argparse
import json
import secrets
from datetime import datetime, timedelta, timezone

import httpx


def require(condition, problem: str) -> None:
    if not condition:
        raise RuntimeError(problem)


def approve(client: httpx.Client, key: str, value: object) -> None:
    proposal = (
        client.post(
            "/preferences/proposals",
            json={
                "task_id": "planning-flow",
                "key": key,
                "value": value,
            },
        )
        .raise_for_status()
        .json()
    )
    client.post(
        f"/approvals/{proposal['id']}/decision", json={"decision": "approve"}
    ).raise_for_status()


def events(client: httpx.Client, url: str, body: dict) -> list[dict]:
    response = client.post(url, json=body).raise_for_status()
    data = [json.loads(row[5:]) for row in response.text.splitlines() if row.startswith("data: {")]
    kinds = {event["type"] for event in data}
    require("done" in kinds and "error" not in kinds, "事件流未正常结束")
    return data


def plan(client: httpx.Client, message: str, edits: dict, city: str) -> dict:
    chat = (
        client.post("/conversations", json={"title": f"回归 · {city}"})
        .raise_for_status()
        .json()["id"]
    )
    stream = events(client, f"/chat/stream/{chat}", {"content": message})
    call = next((e["payload"] for e in stream if e["type"] == "tool_call"), None)
    require(call is not None, f"{city} 未出现确认表单")
    form = call["arguments"]["initial_values"]
    require(form["destination"] == city and form["days"] == 2, f"{city} 基本信息识别有误")
    events(
        client,
        f"/chat/tools/{call['call_id']}/result",
        {
            "tool": "collect_trip_requirements",
            "status": "completed",
            "result": {**form, "details": edits},
        },
    )
    draft = client.get(f"/drafts/{chat}").raise_for_status().json()["content"]
    days = draft["itinerary"]
    require(len(days) == 2 and draft["requirement"]["destination"] == city, f"{city} 草稿不完整")
    require(
        all(s["period"] not in {"evening", "night"} for s in days[-1]["slots"]),
        f"{city} 最后一天出现离开后的晚间活动",
    )
    return draft


def check(client: httpx.Client) -> None:
    account = "wpcheck_" + secrets.token_hex(6)
    signup = client.post(
        "/users/register",
        json={
            "username": account,
            "email": account + "@example.com",
            "password": secrets.token_urlsafe(24),
        },
    ).raise_for_status()
    client.headers["Authorization"] = "Bearer " + signup.json()["access_token"]
    approve(client, "food_preferences", ["不吃辣"])
    approve(client, "budget", 2999)
    start = datetime.now(timezone(timedelta(hours=8))).date() + timedelta(days=7)
    end = start + timedelta(days=1)
    when = f"{start.year}年{start.month}月{start.day}日"
    first = plan(
        client,
        f"我和朋友两位成人，{when}早上10点到杭州，{end.month}月{end.day}日下午5点离开，"
        "预算共2000元，必去西湖，节奏轻松，不去灵隐寺。请帮我规划两日行程。",
        {"arrival_time": "10:30", "style": "标准"},
        "杭州",
    )
    req = first["requirement"]
    require(
        req["adults"] == 2 and req["budget"] == 2000 and "不吃辣" in req["food_preferences"],
        "本次要求与已确认偏好未正确合并",
    )
    require((req["arrival_time"], req["departure_time"]) == ("10:30", "17:00"), "表单改时未生效")
    require(
        "标准" in req["styles"] and not any("轻松" in s or s == "慢游" for s in req["styles"]),
        "旧节奏未被替换",
    )
    titles = [s["title"] for d in first["itinerary"] for s in d["slots"]]
    require(
        any("西湖" in t for t in titles) and not any("灵隐寺" in t for t in titles), "杭州选点不符"
    )
    print("杭州通过，人数、改时、风格替换、预算和偏好已核对。", flush=True)

    client.delete("/preferences/food_preferences").raise_for_status()
    saved = client.get("/preferences").raise_for_status().json()["items"]
    require({p["key"] for p in saved} == {"budget"}, "删除偏好后的账户状态有误")
    second = plan(
        client,
        f"计划{when}去上海，两天，必去上海迪士尼乐园，首日早上九点抵达，第二天16:30离开",
        {"use_preferences": False},
        "上海",
    )
    req = second["requirement"]
    require(req["budget"] is None and not req["food_preferences"], "单次忽略偏好未生效")
    require(req["arrival_time"] == "09:00" and req["departure_time"] == "16:30", "上海时间识别有误")
    require(
        not req["avoid_places"] and not any("西湖" in x for x in req["must_visit"]),
        "沿用了杭州的要求",
    )
    require(
        any("迪士尼" in s["title"] for d in second["itinerary"] for s in d["slots"]),
        "上海未排入迪士尼",
    )
    print("上海通过，偏好删除、单次忽略、跨会话隔离和景点已核对。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="创建本地测试账号并调用两次真实行程规划，会使用模型额度。"
    )
    parser.add_argument("--port", type=int, default=18000)
    parser.add_argument("--live", action="store_true", help="实际运行并写入测试数据")
    args = parser.parse_args()
    if not args.live:
        parser.print_help()
    else:
        with httpx.Client(
            base_url=f"http://127.0.0.1:{args.port}/api/v1", trust_env=False, timeout=210
        ) as api:
            check(api)
