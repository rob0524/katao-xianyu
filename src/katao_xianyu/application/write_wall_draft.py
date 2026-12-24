from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from katao_xianyu.domain.models import ListingDraft, WonCard
from katao_xianyu.infrastructure.json_listing_drafts import (
    JsonListingDraftsStore,
    batch_from_source_task,
)


def _missing_for(card: WonCard, draft: ListingDraft, *, image_url: str, crop_path: str) -> list[str]:
    missing: list[str] = []
    identity = card.identity
    if not (identity.year or identity.year_raw):
        missing.append("identity.year")
    if not identity.brand:
        missing.append("identity.brand")
    if not (identity.series or identity.series_display):
        missing.append("identity.series")
    if not (identity.player_query or identity.players):
        missing.append("identity.player")
    if not draft.title or draft.title == draft.external_id:
        missing.append("title")
    if not image_url and not crop_path:
        missing.append("image")
    return missing


def wall_status(
    *,
    missing: list[str],
    goofish_product_id: str | None,
    listed_at: str | None,
    error: str | None = None,
    publish_status: str | None = None,
) -> str:
    if error:
        return "failed"
    if publish_status in {"sold", "down_shelved", "confirmed"}:
        return publish_status
    if publish_status == "listed" or listed_at:
        return "listed"
    if goofish_product_id and publish_status is None:
        return "listed"
    if missing:
        return "draft"
    return "ready"


@dataclass(frozen=True)
class WallDraftWriter:
    store: JsonListingDraftsStore

    def from_parts(
        self,
        card: WonCard,
        draft: ListingDraft,
        *,
        image_url: str = "",
        crop_path: str | Path = "",
        goofish_product_id: str | None = None,
        listed_at: str | None = None,
        error: str | None = None,
        publish_status: str | None = None,
        existing: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        existing = existing or {}
        image = (image_url or existing.get("image_url") or "").strip()
        crop = str(crop_path or existing.get("crop_path") or "").strip()
        product_id = goofish_product_id
        if product_id is None:
            raw_pid = existing.get("goofish_product_id")
            product_id = str(raw_pid) if raw_pid else None
        listed = listed_at if listed_at is not None else existing.get("listed_at")
        missing = _missing_for(card, draft, image_url=image, crop_path=crop)
        # Image present clears image gap even if identity incomplete
        if image or crop:
            missing = [m for m in missing if m != "image"]
        effective_pub_status = publish_status
        if effective_pub_status is None and existing.get("status") in {
            "sold",
            "down_shelved",
            "confirmed",
        }:
            effective_pub_status = str(existing["status"])
        status = wall_status(
            missing=missing,
            goofish_product_id=product_id,
            listed_at=str(listed) if listed else None,
            error=error,
            publish_status=effective_pub_status,
        )
        row: dict[str, Any] = {
            "item_id": card.external_id,
            "batch": batch_from_source_task(card.source_task),
            "title": draft.title,
            "content": draft.content,
            "deal_price_yuan": card.cost_yuan,
            "xianyu_price_yuan": draft.price_fen / 100,
            "image_url": image,
            "crop_path": crop,
            "status": status,
            "goofish_product_id": product_id,
            "listed_at": listed,
        }
        if missing and status == "draft":
            row["missing"] = missing
        if error:
            row["error"] = error
        return row

    def upsert_row(self, row: dict[str, Any]) -> dict[str, Any]:
        return self.store.upsert(row)

    def get_existing(self, item_id: str) -> dict[str, Any] | None:
        for row in self.store.list_drafts():
            if str(row.get("item_id")) == item_id:
                return row
        return None
