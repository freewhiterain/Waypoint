"""Exercise the bundled dataset through the public catalogue search boundary."""

from datetime import date

import pytest

from app.places.catalog import PlaceCatalog, named_by
from app.places.identity import place_key
from app.schemas.planning import TravelRequirement


@pytest.fixture(scope="module")
def catalog():
    return PlaceCatalog()


@pytest.mark.parametrize(
    ("city", "request_name", "landmark"),
    [
        ("北京", "北京环球影城", "北京环球度假区"),
        ("上海", "上海迪士尼乐园", "上海迪士尼度假区"),
        ("上海", "迪斯尼", "上海迪士尼度假区"),
        ("杭州", "杭州西湖", "西湖风景名胜区"),
        ("杭州", "西溪湿地", "西溪国家湿地公园"),
        ("成都", "成都熊猫基地", "成都大熊猫繁育研究基地"),
        ("南京", "中山陵", "中山陵景区"),
        ("深圳", "大梅沙", "大梅沙海滨公园"),
        ("广州", "小蛮腰", "广州塔"),
        ("重庆", "解放碑", "解放碑步行街"),
        ("苏州", "苏博", "苏州博物馆"),
        ("武汉", "武大", "武汉大学"),
    ],
)
def test_must_visit_ranks_the_landmark_first(catalog, city, request_name, landmark):
    requirement = TravelRequirement(
        destination=city, departure_date=date(2028, 10, 1), days=2, must_visit=[request_name]
    )
    picks = catalog.shortlist(requirement, "attractions")
    assert picks[0].name == landmark
    assert all(record.city == city for record in picks)
    assert [p.name for p in picks if named_by(p.name, [request_name])] == [landmark]


@pytest.mark.parametrize(
    ("record", "needle"),
    [
        ("北京(通州)大运河文化旅游景区", "北京环球影城"),
        ("国家会展中心(上海)", "上海迪士尼乐园"),
        ("超级时空魔方(成都)元宇宙体验馆", "成都熊猫基地"),
        ("梦幻世界(上海迪士尼乐园店)", "上海迪士尼乐园"),
        ("故宫珍宝馆", "故宫"),
        ("苏州博物馆西馆", "苏州博物馆"),
        ("上海迪士尼度假区", "迪士尼小镇"),
        ("黄浦江游览（东方明珠码头）", "东方明珠"),
        ("北京大学", "北京"),
        ("慕田峪长城", "八达岭长城"),
        ("北京路步行街", "南京路步行街"),
        ("西湖游船", "西湖"),
        ("南京大牌档(夫子庙平江府店)", "夫子庙"),
        ("水立方（商场店）", "水立方"),
        ("上海博物馆(东馆)", "上海博物馆"),
        ("湖畔客栈(断桥店)", "湖畔客栈(灵隐店)"),
        ("白雨小馆(朝阳店)", "朝阳店"),
        ("城市游船(观景码头)", "观景码头"),
        ("秦始皇帝陵博物院(兵马俑)", "兵马俑剧场"),
        ("西湖风景名胜区", ""),
    ],
)
def test_shared_city_qualifier_or_partial_title_is_not_a_landmark(record, needle):
    assert not named_by(record, [needle])
    assert not named_by(needle, [record])
    assert place_key(record) != place_key(needle)


@pytest.mark.parametrize(
    ("record", "needle"),
    [
        ("鸟巢(国家体育场)", "国家体育场"),
        ("水立方（国家游泳中心）", "水立方"),
        ("秦始皇帝陵博物院(兵马俑)", "兵马俑"),
        ("故宫博物院", " 北京市·故宫 "),
        ("故宫博物院", "紫禁城"),
        ("西湖风景名胜区", "西湖景区"),
        ("北京(通州)大运河文化旅游景区", "通州大运河"),
        ("WeLope玄武湖探险乐园", "ｗｅｌｏｐｅ 玄武湖探险乐园"),
        ("八达岭长城", "长城"),
        ("唐宫·海鲜舫（王府井店）", "唐宫海鲜舫(王府井店)"),
    ],
)
def test_genuine_aliases_are_symmetric(record, needle):
    assert named_by(record, ["无此地点", needle])
    assert named_by(needle, [record])


def test_an_empty_query_does_not_change_normal_city_ranking(catalog):
    options = dict(destination="杭州", departure_date=date(2028, 10, 1), days=2)
    popular = catalog.shortlist(TravelRequirement(**options), "attractions")
    blank = catalog.shortlist(TravelRequirement(**options, must_visit=["　"]), "attractions")
    assert [p.id for p in popular] == [p.id for p in blank]
    assert not named_by("灵隐寺", [])


def test_canonical_keys_match_only_the_same_landmark():
    assert place_key("北京市故宫") == place_key("故宫博物院") == place_key("紫禁城")
    assert place_key("鸟巢(国家体育场)") == place_key("国家体育场")
    assert place_key("上海") == place_key("    ") == ""
    assert place_key("长城") != place_key("八达岭长城")
