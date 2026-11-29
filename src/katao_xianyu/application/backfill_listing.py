"""Backfill listing drafts for wins missing from live-summary JSON."""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any, Protocol

from katao_xianyu.application.build_draft import BuildDraft, PricingConfig
from katao_xianyu.application.prepare_listing_image import (
    ImagePrepareError,
    PrepareListingImage,
)
from katao_xianyu.application.write_wall_draft import WallDraftWriter
from katao_xianyu.domain.auction_title_parse import parse_identity_from_auction_title
from katao_xianyu.domain.models import CardIdentity, WonCard


BACKFILL_BATCH = "BACKFILL"
BACKFILL_SOURCE = "backfill"


class ItemImageResolver(Protocol):
    def fetch_main_image_url(self, item_id: str) -> str: ...


def apply_player_hint(identity: CardIdentity, player: str) -> CardIdentity:
    """Use wall-provided player when description has no / incomplete player token."""
    name = (player or "").strip()
    if not name:
        return identity
    if identity.player_query or identity.players:
        if name in identity.players or name == identity.player_query:
            return identity
        players = (name, *identity.players)
        return replace(
            identity,
            players=players,
            player_query=identity.player_query or name,
        )
    return replace(identity, players=(name,), player_query=name)


@dataclass(frozen=True)
class _SingleWin:
    card: WonCard

    def list_wins(self) -> list[WonCard]:
        return [self.card]

    def get_win(self, external_id: str) -> WonCard | None:
        return self.card if external_id == self.card.external_id else None


@dataclass(frozen=True)
class BackfillListing:
    preparer: PrepareListingImage
    writer: WallDraftWriter
    pricing: PricingConfig
    item_images: ItemImageResolver
    require_upload: bool = True

    def build_card(
        self,
        *,
        item_id: str,
        player: str,
        description: str,
        cost_yuan: float,
    ) -> WonCard:
        item_id = str(item_id).strip()
        description = (description or "").strip()
        if not item_id:
            raise ValueError("item_id required")
        if not description:
            raise ValueError("description required")
        if cost_yuan < 0:
            raise ValueError("cost_yuan must be >= 0")

        identity = apply_player_hint(
            parse_identity_from_auction_title(description),
            player,
        )
        return WonCard(
            external_id=item_id,
            source_task=BACKFILL_BATCH,
            auction_title=description,
            cost_yuan=float(cost_yuan),
            image_url="",
            identity=identity,
        )

    def execute(
        self,
        *,
        item_id: str,
        player: str,
        description: str,
        cost_yuan: float,
    ) -> dict[str, Any]:
        card = self.build_card(
            item_id=item_id,
            player=player,
            description=description,
            cost_yuan=cost_yuan,
        )
        try:
            source_url = (self.item_images.fetch_main_image_url(card.external_id) or "").strip()
        except Exception as exc:  # noqa: BLE001
            raise ImagePrepareError(
                f"no source image for {card.external_id}; item page fetch failed: {exc}"
            ) from exc
        if not source_url:
            raise ImagePrepareError(f"no source image for {card.external_id}")

        prepared = self.preparer.execute(
            card.external_id,
            require_public_url=self.require_upload,
            source_url=source_url,
        )
        draft = BuildDraft(_SingleWin(card), self.pricing).from_card(card)
        image_url = prepared.public_url or ""
        crop_path = str(prepared.local_path)
        existing = self.writer.get_existing(card.external_id)
        row = self.writer.from_parts(
            card,
            draft,
            image_url=image_url,
            crop_path=crop_path,
            existing=existing,
        )
        row["batch"] = BACKFILL_BATCH
        row["source"] = BACKFILL_SOURCE
        row["auction_title"] = card.auction_title
        row["player"] = player.strip() or (
            card.identity.player_query
            or (card.identity.players[0] if card.identity.players else "")
        )
        self.writer.upsert_row(row)
        return {
            "ok": True,
            "item_id": card.external_id,
            "title": draft.title,
            "content": draft.content,
            "image_url": image_url,
            "crop_path": crop_path,
            "source_url": prepared.source_url,
            "wall_draft": row,
        }
