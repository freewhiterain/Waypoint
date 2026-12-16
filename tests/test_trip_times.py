import pytest

from app.services.trip_times import extract_trip_times


def test_two_day_hangzhou_request():
    text = (
        "我和朋友两位成人，2026年12月23日早上10点到杭州，12月24日下午5点离开，"
        "预算共2000元，必去西湖，节奏轻松，不去灵隐寺。请帮我规划两日行程。"
    )
    assert extract_trip_times(text) == {"arrival_time": "10:00", "departure_time": "17:00"}


@pytest.mark.parametrize(
    "text, expected",
    [
        (
            "上午九点半抵达，晚上七点十五分返程",
            {"arrival_time": "09:30", "departure_time": "19:15"},
        ),
        ("抵达时间：8:05，回程时间 18：45", {"arrival_time": "08:05", "departure_time": "18:45"}),
        ("上午10点抵达下午5点离开", {"arrival_time": "10:00", "departure_time": "17:00"}),
        (
            "晚上8点到杭州东站，下午5点从杭州返程",
            {"arrival_time": "20:00", "departure_time": "17:00"},
        ),
        ("从北京早上七点出发，中午一点到杭州", {"arrival_time": "13:00"}),
        ("上午11点到，次日16点30分离开杭州", {"arrival_time": "11:00", "departure_time": "16:30"}),
        ("到达杭州是早上八点零五分", {"arrival_time": "08:05"}),
        ("凌晨零点半落地", {"arrival_time": "00:30"}),
        ("到达时间改为中午十二点", {"arrival_time": "12:00"}),
        ("返程改到下午两点半", {"departure_time": "14:30"}),
        ("下午五点离开，改为晚上七点离开", {"departure_time": "19:00"}),
        ("离开时间调整为 17:20", {"departure_time": "17:20"}),
        ("下午5点离开改成晚上7点", {"departure_time": "19:00"}),
        ("晚上十二点返程", {"departure_time": "00:00"}),
    ],
)
def test_explicit_times(text, expected):
    assert extract_trip_times(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "",
        "2026年12月23日到杭州，12月24日返程，2人2000元",
        "早上8点从北京出发，下午三点喝茶",
        "10点到12点参观，下午2点到下午4点休息",
        "下午2点到西湖，4点离开景区，晚上7点吃饭",
        "晚上八点到酒店，上午十点到达博物馆",
        "抵达后八点吃饭，回程前下午四点去机场",
        "25:10抵达，24点离开，返程 19:70",
        "上午16点抵达，晚上8点90分离开",
        "抵达 9:5，回程 17:345",
        "下午5点或6点离开",
        "回程下午4点或5点",
        "下午4点到5点回程",
        "到达 09:30:25，回程时间 7:12:00",
        "早上8点到公司，下午5点到家",
    ],
)
def test_unrelated_or_ambiguous_times_are_ignored(text):
    assert extract_trip_times(text) == {}
