"""Listing title/content templates — wording only; no invented card facts."""

from __future__ import annotations

from katao_xianyu.domain.models import CardIdentity, WonCard

_TITLE_MAX_CHARS = 60

# Keep wording here. Parsers stay in auction_title_parse.py.
_TITLE_PARTS = (
    "{year}",
    "{brand}",
    "{series}",
    "{player}",
    "{parallel}",
    "{serial}",
    "{feature}",
    "{grading}",
)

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


def _clip(text: str, max_chars: int = _TITLE_MAX_CHARS) -> str:
    text = " ".join(text.split())
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 1].rstrip() + "…"


def _player_label(identity: CardIdentity) -> str:
    if identity.player_query:
        return identity.player_query.strip()
    if identity.players:
        return " ".join(identity.players)
    return ""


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
    if not serial:
        return ""
    if "/" in serial:
        right = serial.split("/")[-1].strip().replace("编", "")
        return f"/{right}" if right else ""
    if serial.isdigit():
        # Slash-only parse stores volume in serial (e.g. /199编 → serial=199)
        return f"/{serial}"
    return ""


def _feature_label(identity: CardIdentity) -> str:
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


def render_title(identity: CardIdentity, *, fallback: str = "球星卡") -> str:
    fields = identity_copy_fields(identity)
    parts = [fields[key.strip("{}")] for key in _TITLE_PARTS]
    title = " ".join(p for p in parts if p)
    return _clip(title) if title else _clip(fallback)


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
