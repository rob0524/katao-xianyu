"""Title / content rewrite — thin wrapper over listing_copy templates."""

from __future__ import annotations

from katao_xianyu.domain.listing_copy import render_content, render_title
from katao_xianyu.domain.models import CardIdentity, WonCard


def build_title(
    identity: CardIdentity,
    *,
    fallback: str = "球星卡",
    max_len: int = 60,
) -> str:
    return render_title(identity, fallback=fallback, max_len=max_len)


def build_content(card: WonCard) -> str:
    return render_content(card)


def rewrite_title(card: WonCard) -> str:
    return build_title(card.identity, fallback=card.auction_title or "球星卡")


def rewrite_content(card: WonCard) -> str:
    return build_content(card)
