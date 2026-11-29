from __future__ import annotations

import re

from katao_xianyu.domain.models import CardIdentity

# Prefer auction_title text already present in live-summary.json.
# Do not invent missing fields — leave them empty when the title does not support them.

_BRANDS: tuple[tuple[str, str], ...] = (
    ("upper deck", "Upper Deck"),
    ("panini", "Panini"),
    ("topps", "Topps"),
    ("donruss", "Donruss"),
    ("futera", "Futera"),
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

# League / club / filler words often left in auction titles.
_PLAYER_NOISE_CN: frozenset[str] = frozenset(
    {
        "英超",
        "德甲",
        "西甲",
        "意甲",
        "法甲",
        "欧冠",
        "欧联",
        "世界杯",
        "曼城",
        "曼联",
        "切尔西",
        "阿森纳",
        "利物浦",
        "皇马",
        "巴萨",
        "巴塞罗那",
        "拜仁",
        "德国",
        "葡萄牙",
        "西班牙",
        "巴西",
        "法国",
        "英格兰",
        "意大利",
        "荷兰",
        "阿根廷",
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
    }
)
_PLAYER_PREFIX_PHRASES: tuple[str, ...] = (
    "press proof",
    "world cup",
)
_PLAYER_CODE_TOKENS: frozenset[str] = frozenset(
    {"PZ", "SSP", "RC", "AU", "GU", "JA", "SP", "CSP"}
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
    r"\bGU\b",
    r"\bJA\b",
    r"\bRC\b",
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
_EN_NAME_RE = re.compile(
    r"\b([A-ZÀ-ÖØ-Ý][A-Za-zÀ-öø-ÿ''.-]+(?:\s+[A-ZÀ-ÖØ-Ý][A-Za-zÀ-öø-ÿ''.-]+){0,3})\b"
)
_EN_BRAND_BLOCK: frozenset[str] = frozenset(
    {
        "panini",
        "topps",
        "donruss",
        "futera",
        "bowman",
        "leaf",
        "immaculate",
        "impeccable",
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
            # Remove first occurrence only
            end = idx + len(needle)
            cleaned = (text[:idx] + " " + text[end:]).strip()
            return brand, " ".join(cleaned.split())
    return "", text


def _take_series(text: str) -> tuple[str, str, str]:
    lower = text.lower()
    for alias, (series, display) in _SERIES_ALIASES:
        idx = lower.find(alias.lower())
        if idx >= 0:
            end = idx + len(alias)
            cleaned = (text[:idx] + " " + text[end:]).strip()
            # Drop sibling aliases for the same series (e.g. Immaculate + 爱咪咪)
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
        # /199编 → listing shows /199; keep volume in print_run
        serial = ""
        print_run = match.group("c")
    elif match.group("d"):
        # 94编 → print-run only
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
    # Normalize 2025-26 / 2025/26 → ending year when possible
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
    raw = name.strip("·•")
    if len(raw) < 2:
        return True
    if raw in _SERIES_ALIAS_TOKENS or raw in _PLAYER_NOISE_CN:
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
    }:
        return True
    # Long compound leftovers only (avoid short substring false positives)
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
    # Block series English/display tokens case-insensitively
    for token in _SERIES_ALIAS_TOKENS:
        if token.lower() == lower:
            return True
    return False


def _strip_player_prefixes(name: str) -> str:
    """Drop leading parallel/set codes glued onto Latin player names.

    Examples: ``Press Proof Pepe`` → ``Pepe``; ``PZ Jose Maria Gimenez`` →
    ``Jose Maria Gimenez``; ``FIFA Gerard Pique`` → ``Gerard Pique``.
    """
    parts = name.split()
    while parts:
        lowered = " ".join(parts).lower()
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


def _take_players(text: str) -> tuple[tuple[str, ...], str]:
    """Extract player labels without guessing beyond tokens still in the title.

    Prefer Latin player names when present; never treat series aliases / league
    scene words / parallel codes (英超、革命、Press Proof、PZ、FIFA, …) as players.
    """
    players: list[str] = []
    remaining = text

    for match in _EN_NAME_RE.finditer(text):
        raw_name = match.group(1).strip()
        name = _strip_player_prefixes(raw_name)
        if not name or _is_blocked_player_token(name):
            continue
        # Require at least first+last for Latin names, or a long single token
        parts = name.split()
        if len(parts) == 1 and len(parts[0]) < 4:
            continue
        if len(parts) == 1 and parts[0].lower() in _PLAYER_BLOCK_EN:
            continue
        if name not in players:
            players.append(name)
        remaining = remaining.replace(match.group(0), " ")

    cn_players: list[str] = []
    for match in _CN_NAME_RE.finditer(text):
        name = match.group(0).strip("·•")
        if _is_blocked_player_token(name):
            continue
        if name not in cn_players:
            cn_players.append(name)
        remaining = remaining.replace(match.group(0), " ")

    if not players:
        players = cn_players
    else:
        # Keep Chinese names as secondary labels when English already chosen
        for name in cn_players:
            if name not in players:
                players.append(name)

    return tuple(players), " ".join(remaining.split())


_PRODUCT_LINE_RE = re.compile(
    r"\bPress\s+Proof\b|\bCase\s+Hit\b|\bSuperfractor\b",
    flags=re.IGNORECASE,
)


def parse_identity_from_auction_title(title: str) -> CardIdentity:
    """Parse structured identity from auction_title. Empty fields stay empty."""
    if not title or not title.strip():
        return CardIdentity()

    text = _strip_noise(title)
    year, year_raw, text = _take_year(text)
    brand, text = _take_brand(text)
    series, series_display, text = _take_series(text)
    serial, print_run, text = _take_serial(text)
    attribute_form, signed, parallels, text = _take_attributes(text)
    # Drop parallel/product-line labels so they cannot steal the player slot.
    text = " ".join(_PRODUCT_LINE_RE.sub(" ", text).split())
    # Only extract player tokens when the title already looks structured.
    # Avoid treating arbitrary Chinese phrases as player names.
    # Include print_run: slash/solo forms (/99编, 94编) leave serial empty.
    if year or brand or series or serial or print_run or attribute_form:
        players, _rest = _take_players(text)
    else:
        players = ()
    player_query = players[0] if players else ""

    return CardIdentity(
        year=year,
        year_raw=year_raw or year,
        brand=brand,
        series=series,
        series_display=series_display or series,
        players=players,
        player_query=player_query,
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
        serial=pick(primary.serial, fallback.serial),
        print_run=primary.print_run if primary.print_run is not None else fallback.print_run,
        parallel=primary.parallel or fallback.parallel,
        parallel_phrases=primary.parallel_phrases or fallback.parallel_phrases,
        signed=primary.signed or fallback.signed,
        attribute_form=pick(primary.attribute_form, fallback.attribute_form),
        grading=primary.grading if primary.grading is not None else fallback.grading,
        raw={**fallback.raw, **primary.raw},
    )
