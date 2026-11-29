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
    ("inception", ("Inception", "盗梦")),
    ("盗梦", ("Inception", "盗梦")),
    ("museum", ("Museum Collection", "博物馆")),
    ("博物馆", ("Museum Collection", "博物馆")),
    ("元年", ("Donruss", "元年")),
    ("欧冠", ("UCL", "欧冠")),
    ("世界杯", ("World Cup", "世界杯")),
)

_NOISE_PATTERNS = (
    r"^【[^】]*】",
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

_SERIAL_RE = re.compile(
    r"(?P<a>\d+)\s*/\s*(?P<b>\d+)\s*编?|(?P<slash>/\s*(?P<c>\d+)\s*编)"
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
_EN_NAME_RE = re.compile(r"\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+){0,3})\b")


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
    else:
        serial = match.group("c") or ""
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


def _take_players(text: str) -> tuple[tuple[str, ...], str]:
    """Extract player labels without guessing beyond tokens still in the title."""
    players: list[str] = []
    remaining = text

    # Prefer explicit Chinese names still present after structured tokens removed.
    for match in _CN_NAME_RE.finditer(text):
        name = match.group(0).strip("·•")
        if len(name) < 2:
            continue
        # Skip leftover series/product Chinese already handled elsewhere
        if name in {
            "爱咪咪",
            "王权",
            "编年史",
            "杜蕾斯",
            "杜雷斯",
            "马赛克",
            "梅林",
            "旗舰",
            "盗梦",
            "博物馆",
            "元年",
            "欧冠",
            "世界杯",
            "物料",
            "签字",
            "卡签",
            "切割",
            "银折",
            "新秀",
        }:
            continue
        if name not in players:
            players.append(name)
        remaining = remaining.replace(match.group(0), " ")

    if not players:
        for match in _EN_NAME_RE.finditer(text):
            name = match.group(1).strip()
            if name.lower() in {b[0] for b in _BRANDS} | {
                "panini",
                "topps",
                "donruss",
                "immaculate",
                "royalty",
                "chrome",
                "prizm",
                "select",
                "world",
                "cup",
            }:
                continue
            if name not in players:
                players.append(name)
            remaining = remaining.replace(match.group(0), " ")

    return tuple(players), " ".join(remaining.split())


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
    # Only extract player tokens when the title already looks structured.
    # Avoid treating arbitrary Chinese phrases as player names.
    if year or brand or series or serial or attribute_form:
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
