"""Match user-named landmarks to catalogue identities without promoting city labels."""

import re
import unicodedata
from functools import lru_cache

# Explicit names preserve distinctions a fuzzy score loses (museum vs annex,
# resort vs adjoining shopping district). Qualify aliases only in their city.
_LANDMARKS = {
    "北京": (
        ("北京环球度假区", "环球度假区", "环球影城", "环球"),
        ("故宫博物院", "故宫", "紫禁城"),
        ("北京大学", "北大"),
        ("中国国家博物馆", "国家博物馆", "国博"),
        ("奥林匹克森林公园", "奥森"),
        ("鸟巢", "国家体育场"),
        ("水立方", "国家游泳中心"),
    ),
    "杭州": (
        ("西湖风景名胜区", "西湖", "西湖景区", "西湖风景区"),
        ("西溪国家湿地公园", "西溪湿地", "西溪湿地公园"),
        ("断桥残雪", "西湖断桥", "断桥"),
        ("千岛湖景区", "千岛湖"),
    ),
    "上海": (
        ("上海迪士尼度假区", "迪士尼度假区", "迪士尼", "迪士尼乐园"),
        ("东方明珠", "东方明珠塔", "东方明珠广播电视塔"),
        ("上海博物馆", "上博"),
    ),
    "成都": (
        ("成都大熊猫繁育研究基地", "大熊猫繁育研究基地", "熊猫基地", "大熊猫基地"),
        ("都江堰景区", "都江堰"),
    ),
    "南京": (
        ("中山陵景区", "中山陵"),
        ("玄武湖景区", "玄武湖", "玄武湖公园"),
        ("南京博物院", "南博"),
        ("红山森林动物园", "红山动物园"),
    ),
    "苏州": (("苏州博物馆", "苏博"), ("平江路历史街区", "平江路")),
    "广州": (("广州塔", "小蛮腰"),),
    "武汉": (("武汉大学", "武大"), ("湖北省博物馆", "湖北省博")),
    "重庆": (("解放碑步行街", "解放碑"),),
    "深圳": (("大梅沙海滨公园", "大梅沙", "大梅沙公园"),),
}


def _alias_index() -> dict[str, str]:
    index = {}
    for city, groups in _LANDMARKS.items():
        for primary, *aliases in groups:
            for name in (primary, *aliases):
                index[name] = primary
                stem = name.removeprefix(city)
                index[city + stem] = index[city + "市" + stem] = primary
    return index


_ALIASES = _alias_index()
_SEPARATORS = re.compile(r"[\s·•・()]+")
_TRAILING_LABEL = re.compile(r"(.+)\(([^()]+)\)$")
_BRANCH_SUFFIXES = ("店", "分馆", "东馆", "西馆", "南馆", "北馆", "码头", "入口", "出口")


@lru_cache(maxsize=8192)
def _identity(text: str) -> tuple[str, str, str | None]:
    name = unicodedata.normalize("NFKC", text).strip().casefold().replace("迪斯尼", "迪士尼")
    key = _SEPARATORS.sub("", name)
    if len(key) < 2 or key.removesuffix("市") in _LANDMARKS:
        return "", "", None
    stem = key
    primary = _ALIASES.get(key)
    if label := _TRAILING_LABEL.fullmatch(name):
        stem = _SEPARATORS.sub("", label[1])
        alternative = _SEPARATORS.sub("", label[2])
        # Canonicalise a bracketed alias only when both sides agree.
        # A branch or pier can contain a landmark's name without being it.
        if stem in _ALIASES and _ALIASES[stem] == _ALIASES.get(alternative):
            primary = _ALIASES[stem]
    return key, stem, primary


def place_key(name: str) -> str:
    """Stable full identity for exact comparison, not a partial search token."""
    key, _, primary = _identity(name)
    return primary or key


def named_by(name: str, terms: list[str]) -> bool:
    """Prefer a resolved identity. Retain partial queries for ordinary names."""
    if not name or not terms:
        return False
    key, stem, primary = _identity(name)
    if not key:
        return False
    for term in terms:
        if not term:
            continue
        other, query, target = _identity(term)
        if not other:
            continue
        if key == other or (primary is not None and primary == target):
            return True
        # A scoped alias is definitive. Two distinct qualified names must
        # also match in full, even if they share a restaurant chain name.
        if primary or target or (key != stem and other != query):
            continue
        if min(len(stem), len(query)) >= 2 and (stem in query or query in stem):
            return True
        # Unknown aliases such as 秦始皇帝陵博物院(兵马俑) can still match a
        # complete parenthetical name, never a fragment of that qualifier.
        if key == stem + query and not query.endswith(_BRANCH_SUFFIXES):
            return True
        if other == query + stem and not stem.endswith(_BRANCH_SUFFIXES):
            return True
    return False
