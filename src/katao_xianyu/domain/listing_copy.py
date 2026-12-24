"""Listing title/content templates — wording only; no invented card facts."""

from __future__ import annotations

import re

from katao_xianyu.domain.models import CardIdentity, WonCard

# Goofish publish_shop.title hard limit (2026-12-01 measured): CJK counts as 2.
_TITLE_MAX = 60
_CONTENT_MAX = 5000
_CONTENT_MIN = 5
# Optional trailing sales phrase — dropped first when over budget.
_TITLE_SUFFIX = "卡品如图 不退不换"

# Content template kept from 08d59c9 (intro redesign not approved yet).
_CONTENT_TEMPLATE = """【商品说明】
年份：{year}
品牌：{brand}
系列：{series}
球员：{player}{team_line}{serial_line}{parallel_line}{feature_line}{grading_line}

【品相】
卡品如图，不退不换。如图所示，细节请看图。有疑问先沟通再下单。

【发货】
付款后尽快发出，支持闲鱼物流。
"""


def goofish_len(text: str) -> int:
    """闲管家计字：编码大于 127 的字符计 2，其余计 1。"""
    return sum(2 if ord(ch) > 127 else 1 for ch in (text or ""))


def goofish_clip(text: str, max_len: int = _TITLE_MAX) -> str:
    out: list[str] = []
    used = 0
    for ch in text or "":
        add = 2 if ord(ch) > 127 else 1
        if used + add > max_len:
            break
        out.append(ch)
        used += add
    return "".join(out).rstrip()


def validate_listing_copy(title: str, content: str) -> None:
    """Raise ValueError if title/content break Goofish limits."""
    title = title or ""
    content = content or ""
    tlen = goofish_len(title)
    if not (1 <= tlen <= _TITLE_MAX):
        raise ValueError(
            f"title goofish_len={tlen} out of 1..{_TITLE_MAX}: {title!r}"
        )
    clen = goofish_len(content)
    if not (_CONTENT_MIN <= clen <= _CONTENT_MAX):
        raise ValueError(
            f"content goofish_len={clen} out of {_CONTENT_MIN}..{_CONTENT_MAX}"
        )


def _norm_spaces(text: str) -> str:
    return " ".join((text or "").split())


def _is_latin_name(name: str) -> bool:
    return bool(re.search(r"[A-Za-zÀ-ÖØ-öø-ÿ]", name or ""))


def _player_label(identity: CardIdentity) -> str:
    """Content/player field — keep previous behaviour (player_query first)."""
    if identity.player_query:
        return identity.player_query.strip()
    if identity.players:
        return " ".join(identity.players)
    return ""


def _player_en(identity: CardIdentity) -> str:
    """All Latin player names (dual-player cards keep both)."""
    seen: list[str] = []
    seen_lower: set[str] = set()
    if identity.player_query and _is_latin_name(identity.player_query):
        q = identity.player_query.strip()
        seen.append(q)
        seen_lower.add(q.lower())
    for name in identity.players:
        if not _is_latin_name(name):
            continue
        cleaned = name.strip()
        if cleaned.lower() in seen_lower:
            continue
        seen.append(cleaned)
        seen_lower.add(cleaned.lower())
    return " ".join(seen)


def _player_cn_parts(identity: CardIdentity) -> list[str]:
    out: list[str] = []
    for name in identity.players:
        if not _is_latin_name(name) and name not in out:
            out.append(name)
    if (
        identity.player_query
        and not _is_latin_name(identity.player_query)
        and identity.player_query not in out
    ):
        out.insert(0, identity.player_query.strip())
    return out


def _parallel_label(identity: CardIdentity) -> str:
    if identity.parallel_phrases:
        return " ".join(identity.parallel_phrases)
    if identity.parallel:
        return " ".join(identity.parallel)
    return ""


def print_run_label(identity: CardIdentity) -> str:
    """Listing serial: print-run only, e.g. /99 — never 89/99."""
    if identity.print_run:
        run = str(identity.print_run).strip().replace("编", "")
        return f"/{run}" if run else ""
    serial = (identity.serial or "").strip().replace("编", "")
    if "/" in serial:
        right = serial.split("/")[-1].strip().replace("编", "")
        return f"/{right}" if right else ""
    return ""


def _feature_parts(identity: CardIdentity) -> list[str]:
    """签字/完美签/物料/亲穿 etc. Keep auction wording; do not invent."""
    parts: list[str] = []
    attr = (identity.attribute_form or "").strip()
    if attr:
        for token in attr.split():
            if token and token not in parts:
                parts.append(token)
    elif identity.signed:
        parts.append("签字")
    for extra in identity.extras:
        e = extra.strip()
        if e and e not in parts:
            parts.append(e)
    return parts


def _feature_label(identity: CardIdentity) -> str:
    """Content feature line — same as before when only attribute_form/signed exist."""
    if identity.extras:
        return " ".join(_feature_parts(identity))
    if identity.signed or identity.attribute_form:
        return identity.attribute_form or "签字"
    return ""


def identity_copy_fields(identity: CardIdentity) -> dict[str, str]:
    year = identity.year_raw or identity.year or ""
    series = identity.series_display or identity.series or ""
    return {
        "year": year,
        "brand": identity.brand or "",
        "series": series,
        "player": _player_label(identity),
        "parallel": _parallel_label(identity),
        "serial": print_run_label(identity),
        "feature": _feature_label(identity),
        "grading": str(identity.grading) if identity.grading else "",
    }


def _series_title_parts(identity: CardIdentity) -> tuple[str, str]:
    """Return (series_main, series_nick) for the title slot order."""
    series_id = (identity.series or "").strip()
    series_display = (identity.series_display or series_id).strip()
    if not series_id and not series_display:
        return "", ""
    display_is_cn = bool(series_display) and not _is_latin_name(series_display)
    id_is_latin = bool(series_id) and _is_latin_name(series_id)
    if id_is_latin and display_is_cn and series_display != series_id:
        nick = series_display if series_display.endswith("系列") else f"{series_display}系列"
        return series_id, nick
    if series_display:
        return series_display, ""
    return series_id, ""


def _join_parts(parts: list[str]) -> str:
    return _norm_spaces(" ".join(p for p in parts if p))


def _shorten_series(series: str) -> str:
    words = series.split()
    if len(words) <= 1:
        return series
    fillers = {"the", "collection", "series", "edition", "soccer", "football", "ucl"}
    kept = [w for w in words if w.lower() not in fillers]
    if kept and len(kept) < len(words):
        return " ".join(kept)
    return " ".join(words[:-1])


def render_title(
    identity: CardIdentity,
    *,
    fallback: str = "球星卡",
    max_len: int = _TITLE_MAX,
) -> str:
    """08d59c9 field order, compressed to Goofish ≤max_len (drop low-priority slots first)."""
    budget = max(1, min(int(max_len), _TITLE_MAX))
    year = identity.year_raw or identity.year or ""
    brand = identity.brand or ""
    series_main, series_nick = _series_title_parts(identity)
    en = _player_en(identity)
    cn_parts = list(_player_cn_parts(identity))
    teams = list(identity.teams)
    nationalities = list(identity.nationalities)
    nicknames = list(identity.nicknames)
    features = list(_feature_parts(identity))
    parallel = _parallel_label(identity)
    serial = print_run_label(identity)
    include_suffix = False  # 60 budget: sales phrase stays in content, not title
    include_en = True
    include_series_nick = True

    def compose() -> str:
        parts: list[str] = [
            year,
            brand,
            series_main,
            en if include_en else "",
            series_nick if include_series_nick else "",
            " ".join(nationalities),
            " ".join(teams),
            " ".join(cn_parts),
            " ".join(nicknames),
            " ".join(features),
            parallel,
            serial,
        ]
        body = _join_parts(parts)
        if not body:
            body = fallback
        if include_suffix:
            return _join_parts([body, _TITLE_SUFFIX])
        return body

    title = compose()

    # Drop order (low → high). Never drop all CN player names while any remain.
    while goofish_len(title) > budget and include_suffix:
        include_suffix = False
        title = compose()

    while goofish_len(title) > budget and nicknames:
        nicknames.pop()
        title = compose()

    while goofish_len(title) > budget and nationalities:
        nationalities.pop()
        title = compose()

    while goofish_len(title) > budget and include_series_nick:
        include_series_nick = False
        title = compose()

    while goofish_len(title) > budget and teams:
        teams.pop()
        title = compose()

    while goofish_len(title) > budget and parallel:
        parallel = ""
        title = compose()

    while goofish_len(title) > budget and len(features) > 1:
        features.pop()  # keep primary 签字/球衣
        title = compose()

    while (
        goofish_len(title) > budget
        and series_main
        and series_main != _shorten_series(series_main)
    ):
        series_main = _shorten_series(series_main)
        title = compose()

    # Drop EN only after optional sell-side tokens — keep CN+EN when budget allows.
    while goofish_len(title) > budget and include_en and cn_parts:
        include_en = False
        title = compose()

    while goofish_len(title) > budget and include_en:
        include_en = False
        title = compose()

    while goofish_len(title) > budget and features:
        features.pop()
        title = compose()

    title = _norm_spaces(title)
    if goofish_len(title) > budget:
        # Prefer clipping from the left of optional middle — hard clip whole string.
        title = goofish_clip(title, budget)
        title = _norm_spaces(title)
    return title or goofish_clip(fallback, budget)


def render_content(card: WonCard) -> str:
    identity = card.identity
    fields = identity_copy_fields(identity)
    year = fields["year"] or "—"
    brand = fields["brand"] or "—"
    series = fields["series"] or "—"
    player = fields["player"] or "—"

    team_line = ""
    if identity.teams:
        team_line = f"\n球队：{' / '.join(identity.teams)}"
    serial_line = f"\n编号：{fields['serial']}" if fields["serial"] else ""
    parallel_line = f"\n平行：{fields['parallel']}" if fields["parallel"] else ""
    feature_line = f"\n特色：{fields['feature']}" if fields["feature"] else ""
    grading_line = f"\n评级：{fields['grading']}" if fields["grading"] else ""

    return _CONTENT_TEMPLATE.format(
        year=year,
        brand=brand,
        series=series,
        player=player,
        team_line=team_line,
        serial_line=serial_line,
        parallel_line=parallel_line,
        feature_line=feature_line,
        grading_line=grading_line,
    ).rstrip() + "\n"
