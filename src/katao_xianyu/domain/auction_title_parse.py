from __future__ import annotations

import re

from katao_xianyu.domain.models import CardIdentity

# Prefer auction_title text already present in live-summary.json.
# Do not invent missing fields — leave them empty when the title does not support them.

_BRANDS: tuple[tuple[str, str], ...] = (
    ("upper deck", "Upper Deck"),
    ("kakawow", "KAKAWOW"),
    ("卡卡沃", "KAKAWOW"),
    ("panini", "Panini"),
    ("topps", "Topps"),
    ("donruss", "Donruss"),
    ("futera", "Futera"),
    ("福特拉", "Futera"),
    ("bowman", "Bowman"),
    ("leaf", "Leaf"),
)

# Longer aliases first. value = (series identity, display name)
_SERIES_ALIASES: tuple[tuple[str, tuple[str, str]], ...] = (
    ("stadium club chrome", ("Stadium Club Chrome", "竞技场")),
    ("stadium chrome", ("Stadium Club Chrome", "竞技场")),
    ("stadium club", ("Stadium Club", "竞技场")),
    ("national treasures", ("National Treasures", "国宝")),
    ("immaculate", ("Immaculate", "爱咪咪")),
    ("爱咪咪", ("Immaculate", "爱咪咪")),
    ("impeccable", ("Impeccable", "Impeccable")),
    ("小真金", ("Impeccable", "Impeccable")),
    ("incredible", ("Incredible", "Incredible")),
    ("revolution", ("Revolution", "革命")),
    ("革命", ("Revolution", "革命")),
    ("royalty", ("Royalty", "王权")),
    ("王权", ("Royalty", "王权")),
    ("chronicles", ("Chronicles", "编年史")),
    ("编年史", ("Chronicles", "编年史")),
    ("donruss", ("Donruss", "杜蕾斯")),
    ("杜蕾斯", ("Donruss", "杜蕾斯")),
    ("杜雷斯", ("Donruss", "杜蕾斯")),
    ("mosaic", ("Mosaic", "马赛克")),
    ("马赛克", ("Mosaic", "马赛克")),
    ("merlin", ("Merlin", "梅林")),
    ("梅林", ("Merlin", "梅林")),
    ("flagship", ("Flagship", "旗舰")),
    ("旗舰", ("Flagship", "旗舰")),
    ("prizm", ("Prizm", "Prizm")),
    ("chrome", ("Chrome", "Chrome")),
    ("select", ("Select", "Select")),
    ("finest", ("Finest", "Finest")),
    ("unique", ("Unique", "Unique")),
    ("inception", ("Inception", "盗梦")),
    ("盗梦", ("Inception", "盗梦")),
    ("museum", ("Museum Collection", "博物馆")),
    ("博物馆", ("Museum Collection", "博物馆")),
    ("元年", ("Donruss", "元年")),
    ("世界杯之路", ("World Cup Road", "世界杯之路")),
    ("欧冠淘汰盒", ("Knockout", "淘汰盒")),
    ("knockout", ("Knockout", "淘汰盒")),
    ("淘汰盒", ("Knockout", "淘汰盒")),
    ("欧冠", ("UCL", "欧冠")),
    ("world cup", ("World Cup", "世界杯")),
    ("世界杯", ("World Cup", "世界杯")),
)

# Series alias strings (CN/EN) must not become player candidates.
_SERIES_ALIAS_TOKENS: frozenset[str] = frozenset(
    alias for alias, _pair in _SERIES_ALIASES
) | frozenset(
    {
        display
        for _alias, (_series, display) in _SERIES_ALIASES
    }
) | frozenset(
    {
        series
        for _alias, (series, _display) in _SERIES_ALIASES
    }
)

_NATIONALITIES: tuple[str, ...] = (
    "英格兰",
    "西班牙",
    "葡萄牙",
    "意大利",
    "阿根廷",
    "比利时",
    "喀麦隆",
    "荷兰",
    "德国",
    "巴西",
    "法国",
    "乌拉圭",
    "克罗地亚",
    "丹麦",
    "瑞典",
    "挪威",
    "波兰",
    "日本",
    "韩国",
    "中国",
    "美国",
    "墨西哥",
    "哥伦比亚",
    "智利",
    "塞尔维亚",
    "瑞士",
    "奥地利",
    "苏格兰",
    "威尔士",
    "爱尔兰",
    "尼日利亚",
    "加纳",
    "塞内加尔",
    "摩洛哥",
    "埃及",
    "澳大利亚",
)

_TEAMS: tuple[str, ...] = (
    "巴塞罗那",
    "曼彻斯特城",
    "曼彻斯特联",
    "拜仁慕尼黑",
    "巴黎圣日耳曼",
    "国际米兰",
    "尤文图斯",
    "多特蒙德",
    "那不勒斯",
    "布伦特福德",
    "热刺",
    "曼城",
    "曼联",
    "切尔西",
    "阿森纳",
    "利物浦",
    "皇马",
    "巴萨",
    "拜仁",
    "大巴黎",
    "巴黎",
    "国米",
    "米兰",
    "尤文",
    "马竞",
    "马德里竞技",
    "塞维利亚",
    "维拉",
    "纽卡斯尔",
    "狼队",
    "莱斯特",
    "埃弗顿",
    "西汉姆",
    "南安普顿",
    "布莱顿",
    "水晶宫",
    "富勒姆",
    "伯恩茅斯",
    "诺丁汉森林",
    "勒沃库森",
    "莱比锡",
    "法兰克福",
    "沃尔夫斯堡",
    "亚特兰大",
    "罗马",
    "拉齐奥",
    "佛罗伦萨",
    "波尔图",
    "本菲卡",
    "里斯本竞技",
    "阿贾克斯",
    "埃因霍温",
    "PSG",
)

# Short team nicknames collapse into the longer form when both appear.
_TEAM_CANONICAL: dict[str, str] = {
    "巴萨": "巴塞罗那",
    "巴黎": "巴黎圣日耳曼",
    "大巴黎": "巴黎圣日耳曼",
    "PSG": "巴黎圣日耳曼",
    "国米": "国际米兰",
    "尤文": "尤文图斯",
    "拜仁": "拜仁慕尼黑",
    "曼城": "曼彻斯特城",
    "曼联": "曼彻斯特联",
    "马竞": "马德里竞技",
}

# League / filler words often left in auction titles (not teams/nationalities).
_PLAYER_NOISE_CN: frozenset[str] = frozenset(
    {
        "英超",
        "德甲",
        "西甲",
        "意甲",
        "法甲",
        "欧冠",
        "欧联",
        "欧战",
        "欧洲杯",
        "法国欧洲杯",
        "世界杯",
        "二娃",
        "特卡",
        "折射",
        "收藏",
        "必备",
        "俱乐部",
        "历史签",
        "大比例",
        "已拍",
        "多图",
        "看品",
        "金球先生",
        "俱乐部历史签",
        "已拍多图看",
        "已拍多图",
        "多图看",
        "瑕疵如图",
        "收藏必备",
        "传奇签",
        "铜平行",
        "银平行",
        "金平行",
        "德甲旗舰",
        "队盒",
        "手提",
        "福特拉手提",
        "福特拉",
        "球衣",
        "多图已拍看品",
        "多图已拍",
        "已拍看品",
        # Product / layout fillers that glued into spaced CN names (验收 2026-11-30)
        "世界杯之路",
        "之路",
        "淘汰盒",
        "欧冠淘汰盒",
        "双人",
        "双窗",
        "大窗",
        "尾编",
        "普签",
        "足球球星卡",
        "球星卡",
        "镭射签",
        "镭射折",
        "青折",
        "橙折",
        "绿折",
        "蓝折",
        "金折",
        "银折",
    }
)

# Parallel / insert / product codes that must never become player names.
_PLAYER_BLOCK_EN: frozenset[str] = frozenset(
    {
        "press proof",
        "press",
        "proof",
        "fifa",
        "pz",
        "ssp",
        "unique",
        "incredible",
        "kakawow",
        "world",
        "cup",
        "select",
        "prizm",
        "chrome",
        "flagship",
        "merlin",
        "finest",
        "revolution",
        "immaculate",
        "impeccable",
        "royalty",
        "mosaic",
        "chronicles",
        "donruss",
        "panini",
        "topps",
        "futera",
        "bowman",
        "leaf",
    }
)
_PLAYER_PREFIX_PHRASES: tuple[str, ...] = (
    "press proof",
    "world cup",
)
_PLAYER_CODE_TOKENS: frozenset[str] = frozenset(
    {"PZ", "SSP", "RC", "AU", "GU", "JA", "SP", "CSP"}
)

# Known auction nicknames → nicknames field (not primary player).
_NICKNAMES: frozenset[str] = frozenset({"丁丁", "二娃", "小鹿斑比", "佩剑"})

# Longest-first extras kept verbatim from auction title.
_EXTRA_PHRASES: tuple[str, ...] = (
    "patch球皮切割",
    "双窗物料切割",
    "大窗物料切割",
    "球皮切割",
    "物料切割",
    "会员盒独占",
    "大比例SSP",
    "大比例 SSP",
    "大比例",
    "完美签",
    "变化版",
    "球衣卡",
    "GU落场",
    "超低编",
    "镭射签",
    "镭射折",
    "尾编",
    "普签",
    "亲穿",
    "镜面",
    "青折",
    "橙折",
    "绿折",
    "蓝折",
    "双窗",
    "大窗",
    "双人",
    "SSP",
    "切割",
)

_NOISE_PATTERNS = (
    r"^【[^】]*】",
    r"#[^#\s]+#",
    r"拔脚[^\s]*",
    r"腕龙[^\s]*",
    r"代卖",
    r"收藏必备",
    r"瑕疵如图",
    r"卡淘",
    # Do not strip bare GU/JA/RC here — phrases like 「GU落场」 are extras.
)

# a/b编 → serial=a, print_run=b; /c编 or c编 → print_run only
_SERIAL_RE = re.compile(
    r"(?P<a>\d+)\s*/\s*(?P<b>\d+)\s*编?"
    r"|(?P<slash>/\s*(?P<c>\d+)\s*编)"
    r"|(?P<solo>(?P<d>\d+)\s*编)"
)
_YEAR_RE = re.compile(
    r"\b((?:19|20)\d{2}(?:\s*[-/]\s*(?:\d{2}|\d{4}))?)\b"
)
_ATTR_FORMS: tuple[tuple[str, str, bool], ...] = (
    ("卡签 物料", "卡签 物料", True),
    ("签字 物料", "签字 物料", True),
    ("物料签字", "签字 物料", True),
    ("物料 签字", "签字 物料", True),
    ("银折物料签字", "签字 物料", True),
    ("卡签", "卡签", True),
    ("签字", "签字", True),
    ("物料", "物料", False),
    ("切割", "物料", False),
)
_PARALLEL_RE = re.compile(r"([\u4e00-\u9fffA-Za-z0-9]{1,12}折)")
_CN_NAME_RE = re.compile(r"[\u4e00-\u9fff·•]{2,8}")
# Only match at CJK token boundaries — never slice inside 「何塞希门尼斯」.
_CN_SPACED_NAME_RE = re.compile(
    r"(?<![\u4e00-\u9fff])"
    r"([\u4e00-\u9fff]{1,4}(?:\s+[\u4e00-\u9fff]{1,4}){1,2})"
    r"(?![\u4e00-\u9fff])"
)
# Lookbehind avoids requiring \\b so 「佩德罗Hee-chan Hwang」still yields Hee-chan Hwang.
_EN_NAME_RE = re.compile(
    r"(?<![A-Za-zÀ-ÖØ-öø-ÿ])"
    r"([A-ZÀ-ÖØ-Ý][A-Za-zÀ-öø-ÿ''.-]+(?:\s+[A-ZÀ-ÖØ-Ý][A-Za-zÀ-öø-ÿ''.-]+){0,3})"
    r"(?![A-Za-zÀ-ÖØ-öø-ÿ])"
)
_EN_BRAND_BLOCK: frozenset[str] = frozenset(
    {
        "panini",
        "topps",
        "donruss",
        "futera",
        "bowman",
        "leaf",
        "kakawow",
        "immaculate",
        "impeccable",
        "incredible",
        "revolution",
        "royalty",
        "chrome",
        "prizm",
        "select",
        "finest",
        "merlin",
        "flagship",
        "chronicles",
        "mosaic",
        "inception",
        "museum",
        "world",
        "cup",
        "upper",
        "deck",
        "stadium",
        "club",
        "national",
        "treasures",
    }
)


def _strip_noise(title: str) -> str:
    text = title.strip()
    for pat in _NOISE_PATTERNS:
        text = re.sub(pat, " ", text, flags=re.IGNORECASE)
    return " ".join(text.split())


def _take_brand(text: str) -> tuple[str, str]:
    lower = text.lower()
    for needle, brand in _BRANDS:
        idx = lower.find(needle)
        if idx >= 0:
            end = idx + len(needle)
            cleaned = (text[:idx] + " " + text[end:]).strip()
            # Drop sibling aliases for the same brand (卡卡沃 + KAKAWOW, 福特拉 + Futera)
            for other_needle, other_brand in _BRANDS:
                if other_brand != brand:
                    continue
                cleaned_lower = cleaned.lower()
                other_idx = cleaned_lower.find(other_needle.lower())
                if other_idx >= 0:
                    other_end = other_idx + len(other_needle)
                    cleaned = (cleaned[:other_idx] + " " + cleaned[other_end:]).strip()
            return brand, " ".join(cleaned.split())
    return "", text


def _take_series(text: str) -> tuple[str, str, str]:
    lower = text.lower()
    for alias, (series, display) in _SERIES_ALIASES:
        idx = lower.find(alias.lower())
        if idx >= 0:
            end = idx + len(alias)
            cleaned = (text[:idx] + " " + text[end:]).strip()
            for other_alias, (other_series, _other_display) in _SERIES_ALIASES:
                if other_series != series:
                    continue
                cleaned_lower = cleaned.lower()
                other_idx = cleaned_lower.find(other_alias.lower())
                if other_idx >= 0:
                    other_end = other_idx + len(other_alias)
                    cleaned = (cleaned[:other_idx] + " " + cleaned[other_end:]).strip()
            return series, display, " ".join(cleaned.split())
    return "", "", text


def _take_serial(text: str) -> tuple[str, str | None, str]:
    match = _SERIAL_RE.search(text)
    if not match:
        return "", None, text
    if match.group("a") and match.group("b"):
        serial = match.group("a")
        print_run = match.group("b")
    elif match.group("c"):
        serial = ""
        print_run = match.group("c")
    elif match.group("d"):
        serial = ""
        print_run = match.group("d")
    else:
        serial = ""
        print_run = None
    cleaned = (text[: match.start()] + " " + text[match.end() :]).strip()
    return serial, print_run, " ".join(cleaned.split())


def _take_year(text: str) -> tuple[str, str, str]:
    match = _YEAR_RE.search(text)
    if not match:
        return "", "", text
    year_raw = re.sub(r"\s+", "", match.group(1))
    year = year_raw
    parts = re.split(r"[-/]", year_raw)
    if len(parts) == 2 and parts[0].isdigit():
        end = parts[1]
        if len(end) == 2:
            century = parts[0][:2]
            year = f"{century}{end}"
        else:
            year = end
    cleaned = (text[: match.start()] + " " + text[match.end() :]).strip()
    return year, year_raw, " ".join(cleaned.split())


def _take_list(text: str, needles: tuple[str, ...]) -> tuple[tuple[str, ...], str]:
    """Pull known tokens longest-first; preserve first-seen order in the title."""
    hits: list[tuple[int, str]] = []
    remaining = text
    for needle in sorted(needles, key=len, reverse=True):
        idx = remaining.find(needle)
        if idx >= 0:
            hits.append((idx, needle))
            remaining = remaining.replace(needle, " ", 1)
    hits.sort(key=lambda t: t[0])
    ordered: list[str] = []
    for _idx, needle in hits:
        if needle not in ordered:
            ordered.append(needle)
    return tuple(ordered), " ".join(remaining.split())


def _dedupe_teams(teams: tuple[str, ...]) -> tuple[str, ...]:
    """Drop short aliases when the full club name is also present; keep title order.

    「巴塞罗那 巴萨」→「巴塞罗那」. Lone「曼城」stays「曼城」(do not invent 曼彻斯特城).
    """
    if not teams:
        return teams
    full_names = {t for t in teams if t not in _TEAM_CANONICAL}
    out: list[str] = []
    seen_canon: set[str] = set()
    for team in teams:
        canon = _TEAM_CANONICAL.get(team, team)
        if team in _TEAM_CANONICAL and canon in full_names:
            continue
        if canon in seen_canon:
            continue
        out.append(team)
        seen_canon.add(canon)
    return tuple(out)


def _take_extras(text: str) -> tuple[tuple[str, ...], str]:
    extras: list[str] = []
    remaining = text
    for phrase in _EXTRA_PHRASES:
        if phrase in remaining:
            # Normalize spaced SSP variant
            label = "大比例SSP" if phrase in {"大比例 SSP", "大比例SSP"} else phrase
            if label == "SSP" and any(e.startswith("大比例") for e in extras):
                remaining = remaining.replace(phrase, " ", 1)
                continue
            if label not in extras:
                extras.append(label)
            remaining = remaining.replace(phrase, " ", 1)
    return tuple(extras), " ".join(remaining.split())


def _take_nicknames(text: str) -> tuple[tuple[str, ...], str]:
    nicks: list[str] = []
    remaining = text
    # Longest first so 小鹿斑比 wins over 小鹿.
    for nick in sorted(_NICKNAMES, key=len, reverse=True):
        if nick in remaining:
            nicks.append(nick)
            remaining = remaining.replace(nick, " ")
    return tuple(nicks), " ".join(remaining.split())


def _take_attributes(text: str) -> tuple[str, bool, tuple[str, ...], str]:
    attr = ""
    signed = False
    parallels: list[str] = []
    remaining = text
    for phrase, form, is_signed in _ATTR_FORMS:
        if phrase in remaining:
            attr = form
            signed = is_signed or signed
            remaining = remaining.replace(phrase, " ")
            break
    for match in _PARALLEL_RE.finditer(remaining):
        phrase = match.group(1)
        if phrase not in parallels and "平行" not in phrase:
            parallels.append(phrase)
    if parallels:
        for phrase in parallels:
            remaining = remaining.replace(phrase, " ")
    return attr, signed, tuple(parallels), " ".join(remaining.split())


def _is_blocked_player_token(name: str) -> bool:
    raw = name.strip("·• ")
    if len(raw) < 2:
        return True
    if raw in _SERIES_ALIAS_TOKENS or raw in _PLAYER_NOISE_CN:
        return True
    if raw in _NATIONALITIES or raw in _TEAMS or raw in _NICKNAMES:
        return True
    if raw in {
        "物料",
        "签字",
        "卡签",
        "切割",
        "银折",
        "新秀",
        "平行",
        "编",
        "折射",
        "特卡",
        "传奇签",
        "铜平行",
        "银平行",
        "金平行",
        "完美签",
        "亲穿",
        "镜面",
        "球衣卡",
        "变化版",
        "队盒",
        "手提",
    }:
        return True
    for noise in _PLAYER_NOISE_CN:
        if len(noise) >= 4 and noise in raw and noise != raw:
            return True
    lower = raw.lower()
    if lower in _EN_BRAND_BLOCK or lower in _PLAYER_BLOCK_EN:
        return True
    if lower in {b[0] for b in _BRANDS}:
        return True
    if raw.upper() in _PLAYER_CODE_TOKENS:
        return True
    for token in _SERIES_ALIAS_TOKENS:
        if token.lower() == lower:
            return True
    return False


def _strip_player_prefixes(name: str) -> str:
    """Drop leading parallel/set codes glued onto Latin player names."""
    parts = name.split()
    while parts:
        stripped = False
        for phrase in _PLAYER_PREFIX_PHRASES:
            phrase_parts = phrase.split()
            n = len(phrase_parts)
            if len(parts) > n and [p.lower() for p in parts[:n]] == phrase_parts:
                parts = parts[n:]
                stripped = True
                break
        if stripped:
            continue
        head = parts[0]
        if head.upper() in _PLAYER_CODE_TOKENS or head.lower() in _PLAYER_BLOCK_EN:
            parts = parts[1:]
            continue
        break
    return " ".join(parts).strip()


def _take_players(
    text: str, *, dual_card: bool = False
) -> tuple[tuple[str, ...], str]:
    """Extract player labels without guessing beyond tokens still in the title."""
    players: list[str] = []
    remaining = text

    for match in _EN_NAME_RE.finditer(text):
        raw_name = match.group(1).strip()
        name = _strip_player_prefixes(raw_name)
        if not name or _is_blocked_player_token(name):
            continue
        parts = name.split()
        # Allow single Latin token when long enough (FERRAN) or ALLCAPS surname-like
        if len(parts) == 1:
            token = parts[0]
            if len(token) < 4:
                continue
            if token.lower() in _PLAYER_BLOCK_EN or token.lower() in _EN_BRAND_BLOCK:
                continue
        if name not in players:
            players.append(name)
        remaining = remaining.replace(match.group(0), " ")

    cn_players: list[str] = []
    # Prefer spaced CN full names ("费兰 托雷斯") before single tokens.
    # Dual-player cards keep separate CN names ("佩德罗 黄喜灿").
    for match in _CN_SPACED_NAME_RE.finditer(remaining):
        raw = match.group(1).strip()
        bits = raw.split()
        # Drop leading/trailing filler glued onto the name
        while bits and (
            _is_blocked_player_token(bits[0])
            or bits[0] in _TEAMS
            or bits[0] in _NATIONALITIES
        ):
            bits = bits[1:]
        while bits and (
            _is_blocked_player_token(bits[-1])
            or bits[-1] in _TEAMS
            or bits[-1] in _NATIONALITIES
        ):
            bits = bits[:-1]
        if len(bits) < 2:
            continue
        if any(_is_blocked_player_token(b) for b in bits):
            continue
        if any(b in _TEAMS or b in _NATIONALITIES for b in bits):
            continue
        # Merge given+family when a short given name remains (费兰 托雷斯 / 凯文 德布劳内).
        # Never glue two full ≥3-char labels (佩德罗 黄喜灿 / 穆夏拉 穆西亚拉).
        if len(bits) != 2 or min(len(b) for b in bits) >= 3:
            continue
        if dual_card and all(len(b) >= 3 for b in bits):
            continue
        joined = "·".join(bits)
        if _is_blocked_player_token(joined):
            continue
        if joined not in cn_players:
            cn_players.append(joined)
        remaining = remaining.replace(match.group(0), " ")

    for match in _CN_NAME_RE.finditer(remaining):
        name = match.group(0).strip("·•")
        if _is_blocked_player_token(name):
            continue
        # Skip fragments already covered by a spaced name
        if any(name in p for p in cn_players):
            remaining = remaining.replace(match.group(0), " ")
            continue
        if name not in cn_players:
            cn_players.append(name)
        remaining = remaining.replace(match.group(0), " ")

    if not players:
        players = cn_players
    else:
        for name in cn_players:
            if name not in players:
                players.append(name)

    return tuple(players), " ".join(remaining.split())


_PRODUCT_LINE_RE = re.compile(
    r"\bPress\s+Proof\b|\bCase\s+Hit\b|\bSuperfractor\b",
    flags=re.IGNORECASE,
)


def _strip_player_noise_tokens(text: str) -> str:
    """Remove leftover filler tokens so spaced CN names are not glued to 队盒/etc."""
    remaining = text
    for noise in sorted(_PLAYER_NOISE_CN, key=len, reverse=True):
        if noise in remaining:
            remaining = remaining.replace(noise, " ")
    return " ".join(remaining.split())


def _clean_glued_player_name(name: str) -> str:
    """Peel noise/team/nick bits off spaced or ·-joined CN player tokens."""
    raw = (name or "").strip()
    if not raw:
        return ""
    if re.search(r"[A-Za-zÀ-ÖØ-öø-ÿ]", raw):
        return "" if _is_blocked_player_token(raw) else raw
    bits = [b for b in re.split(r"[·•\s]+", raw) if b]
    cleaned: list[str] = []
    for bit in bits:
        if bit in _PLAYER_NOISE_CN or bit in _TEAMS or bit in _NATIONALITIES:
            continue
        if bit in _NICKNAMES:
            continue
        if _is_blocked_player_token(bit):
            continue
        cleaned.append(bit)
    if not cleaned:
        return ""
    if len(cleaned) == 1:
        return cleaned[0]
    return "·".join(cleaned)


def parse_identity_from_auction_title(title: str) -> CardIdentity:
    """Parse structured identity from auction_title. Empty fields stay empty."""
    if not title or not title.strip():
        return CardIdentity()

    dual_card = ("双人" in title) or ("双窗" in title)
    text = _strip_noise(title)
    year, year_raw, text = _take_year(text)
    brand, text = _take_brand(text)
    series, series_display, text = _take_series(text)
    serial, print_run, text = _take_serial(text)
    nationalities, text = _take_list(text, _NATIONALITIES)
    teams, text = _take_list(text, _TEAMS)
    teams = _dedupe_teams(teams)
    nicknames, text = _take_nicknames(text)
    extras, text = _take_extras(text)
    attribute_form, signed, parallels, text = _take_attributes(text)
    text = " ".join(_PRODUCT_LINE_RE.sub(" ", text).split())
    text = _strip_player_noise_tokens(text)
    if year or brand or series or serial or print_run or attribute_form or extras:
        players, _rest = _take_players(text, dual_card=dual_card)
    else:
        players = ()
    players = tuple(
        cleaned
        for cleaned in (_clean_glued_player_name(p) for p in players)
        if cleaned
    )
    # Prefer Latin name as player_query when present (wall search / EN slot).
    player_query = ""
    for name in players:
        if re.search(r"[A-Za-zÀ-ÖØ-öø-ÿ]", name):
            player_query = name
            break
    if not player_query and players:
        player_query = players[0]

    return CardIdentity(
        year=year,
        year_raw=year_raw or year,
        brand=brand,
        series=series,
        series_display=series_display or series,
        players=players,
        player_query=player_query,
        teams=teams,
        nationalities=nationalities,
        nicknames=nicknames,
        extras=extras,
        serial=serial,
        print_run=print_run,
        parallel=parallels,
        parallel_phrases=parallels,
        signed=signed,
        attribute_form=attribute_form,
        raw={"source": "auction_title", "title": title},
    )


def identity_is_empty(identity: CardIdentity) -> bool:
    return not any(
        [
            identity.year,
            identity.year_raw,
            identity.brand,
            identity.series,
            identity.series_display,
            identity.players,
            identity.player_query,
            identity.serial,
            identity.print_run,
        ]
    )


def merge_identity(primary: CardIdentity, fallback: CardIdentity) -> CardIdentity:
    """Fill empty primary fields from fallback; never overwrite non-empty values."""

    def pick(a: str, b: str) -> str:
        return a if a else b

    players = primary.players or fallback.players
    return CardIdentity(
        year=pick(primary.year, fallback.year),
        year_raw=pick(primary.year_raw, fallback.year_raw),
        brand=pick(primary.brand, fallback.brand),
        series=pick(primary.series, fallback.series),
        series_display=pick(primary.series_display, fallback.series_display),
        players=players,
        player_query=pick(primary.player_query, fallback.player_query),
        teams=primary.teams or fallback.teams,
        nationalities=primary.nationalities or fallback.nationalities,
        nicknames=primary.nicknames or fallback.nicknames,
        extras=primary.extras or fallback.extras,
        serial=pick(primary.serial, fallback.serial),
        print_run=primary.print_run if primary.print_run is not None else fallback.print_run,
        parallel=primary.parallel or fallback.parallel,
        parallel_phrases=primary.parallel_phrases or fallback.parallel_phrases,
        signed=primary.signed or fallback.signed,
        attribute_form=pick(primary.attribute_form, fallback.attribute_form),
        grading=primary.grading if primary.grading is not None else fallback.grading,
        raw={**fallback.raw, **primary.raw},
    )
