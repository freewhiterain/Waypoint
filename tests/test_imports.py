import pytest

from app.places.catalog import get_place_catalog
from app.services.imports import parse_booking_confirmation, parse_travel_guide


@pytest.mark.asyncio
async def test_guide_import_filters_promotions_and_checks_covered_places():
    place = get_place_catalog().places("上海", "attractions")[0].name
    text = f"""上海周末攻略
必去打卡：{place}
想吃小笼包和生煎，喜欢拍照慢游。
商务合作：全网最低价，点链接领优惠券！
"""

    result = await parse_travel_guide(text)

    assert result["destination"] == "上海"
    assert result["must_visit"] == [place]
    assert result["food_preferences"] == ["小笼包", "生煎"]
    assert "拍照打卡" in result["styles"] and "慢游" in result["styles"]
    assert "优惠券" not in result["suggested_prompt"]


@pytest.mark.asyncio
async def test_12306_confirmation_extracts_route_dates_train_and_arrival_and_return_times():
    text = "【铁路12306】2026年12月20日 G1234次 北京南站 -> 上海虹桥站，出发时间08:10，到达时间12:45。返程2026-12-22 G1235次 上海虹桥站→北京南站，17:30出发。"

    result = await parse_booking_confirmation(text)

    assert result["origin"] == "北京"
    assert result["destination"] == "上海"
    assert result["departure_date"] == "2026-12-20"
    assert result["days"] == 3
    assert result["arrival_time"] == "12:45"
    assert result["departure_time"] == "17:30"
    assert "G1234" in result["transport_note"]


@pytest.mark.asyncio
async def test_flight_confirmation_extracts_cities_date_arrival_and_flight_code():
    result = await parse_booking_confirmation(
        "南方航空 CZ3901 2026/12/20 广州白云→上海虹桥，14:20起飞，16:50到达。"
    )

    assert result["origin"] == "广州"
    assert result["destination"] == "上海"
    assert result["departure_date"] == "2026-12-20"
    assert result["arrival_time"] == "16:50"
    assert result["departure_time"] is None
    assert result["transport_note"] == "航班 CZ3901"


@pytest.mark.asyncio
async def test_hotel_confirmation_extracts_stay_dates_and_hotel_name():
    result = await parse_booking_confirmation("入住日期：2026-12-20，退房日期：2026-12-22。上海外滩W酒店预订成功。")

    assert result["departure_date"] == "2026-12-20"
    assert result["days"] == 3
    assert result["hotel_name"] == "上海外滩W酒店"
    assert result["suggested_prompt"].startswith("根据我的订单信息规划行程")
