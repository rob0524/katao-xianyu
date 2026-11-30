"""Listing title/content templates — wording only; no invented card facts."""

from __future__ import annotations

import re

from katao_xianyu.domain.models import CardIdentity, WonCard

# User-set listing title budget (2026-11-30). Not a measured Goofish hard limit.
_TITLE_MAX_CHARS = 120
_TITLE_SUFFIX = "卡品如图 不退不换"

# Keep wording here. Parsers stay in auction_title_parse.py.
# Content template unchanged (task 1.6 — title only for now).
_CONTENT_TEMPLATE = """【商品说明】
年份：{year}
品牌：{brand}
系列：{series}
球员：{player}{team_line}{serial_line}{parallel_line}{feature_line}{grading_line}

【品相】
如图所示，细节请看图。有疑问先沟通再下单。

【发货】
付款后尽快发出，支持闲鱼物流。
"""


def _clip_keep_suffix(text: str, *, suffix: str, max_chars: int) -> str:
    text = " ".join(text.split())
    if len(text) <= max_chars:
        return text
    room = max_chars - len(suffix) - 1
    if room < 8:
        return suffix[:max_chars]
    head = text[:room].rstrip(" …")
    if " " in head:
        head = head.rsplit(" ", 1)[0]
    return f"{head} {suffix}"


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


def render_title(identity: CardIdentity, *, fallback: str = "球星卡") -> str:
    """Wall title format (2026-11-30). Skip empty fields; always end with suffix."""
    year = identity.year_raw or identity.year or ""
    brand = identity.brand or ""
    series_main, series_nick = _series_title_parts(identity)
    en = _player_en(identity)
    cn_parts = _player_cn_parts(identity)
    parts: list[str] = [
        year,
        brand,
        series_main,
        en,
        series_nick,
        " ".join(identity.nationalities),
        " ".join(identity.teams),
        " ".join(cn_parts),
        " ".join(identity.nicknames),
        " ".join(_feature_parts(identity)),
        _parallel_label(identity),
        print_run_label(identity),
    ]
    body = " ".join(p for p in parts if p)
    if not body:
        body = fallback
    title = f"{body} {_TITLE_SUFFIX}".strip()
    return _clip_keep_suffix(title, suffix=_TITLE_SUFFIX, max_chars=_TITLE_MAX_CHARS)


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
