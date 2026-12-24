from pathlib import Path

from katao_xianyu.application.build_draft import BuildDraft, PricingConfig
from katao_xianyu.application.write_wall_draft import WallDraftWriter
from katao_xianyu.domain.auction_title_parse import parse_identity_from_auction_title
from katao_xianyu.domain.models import WonCard
from katao_xianyu.infrastructure.json_listing_drafts import JsonListingDraftsStore


def test_wall_draft_ready_and_persists(tmp_path: Path):
    title = "2021 Panini Immaculate 爱咪咪 89/99编 物料 签字 罗德里"
    card = WonCard(
        external_id="153912665",
        source_task="2026-11-27-BAJIAO57-LIVE",
        auction_title=title,
        cost_yuan=292.0,
        image_url="https://images.cardhobby.com/x.jpg",
        identity=parse_identity_from_auction_title(title),
    )
    draft = BuildDraft(_Wins(card), PricingConfig(markup_ratio=1.5)).from_card(card)
    store = JsonListingDraftsStore(tmp_path / "listing-drafts.json")
    writer = WallDraftWriter(store)
    row = writer.from_parts(
        card,
        draft,
        image_url="https://cdn.example.com/153912665.jpg",
        crop_path="state/crops/153912665.jpg",
    )
    assert row["batch"] == "BAJIAO57"
    assert row["deal_price_yuan"] == 292.0
    assert row["xianyu_price_yuan"] == 438.0
    assert row["status"] == "ready"
    assert "missing" not in row
    writer.upsert_row(row)
    loaded = store.list_drafts()
    assert len(loaded) == 1
    assert loaded[0]["item_id"] == "153912665"


def test_wall_draft_marks_missing_image():
    title = "2021 Panini Immaculate 罗德里"
    card = WonCard(
        external_id="1",
        source_task="BAJIAO57-LIVE",
        auction_title=title,
        cost_yuan=10,
        image_url="",
        identity=parse_identity_from_auction_title(title),
    )
    draft = BuildDraft(_Wins(card), PricingConfig(markup_ratio=1.5)).from_card(card)
    row = WallDraftWriter(JsonListingDraftsStore(Path("unused"))).from_parts(card, draft)
    assert row["status"] == "draft"
    assert "image" in row["missing"]


def test_wall_draft_no_publish_stays_confirmed():
    title = "2021 Panini Immaculate 罗德里"
    card = WonCard(
        external_id="1",
        source_task="BAJIAO57-LIVE",
        auction_title=title,
        cost_yuan=100,
        image_url="",
        identity=parse_identity_from_auction_title(title),
    )
    draft = BuildDraft(_Wins(card), PricingConfig(markup_ratio=1.5)).from_card(card)
    row = WallDraftWriter(JsonListingDraftsStore(Path("unused"))).from_parts(
        card,
        draft,
        image_url="https://cdn.example.com/1.jpg",
        goofish_product_id="pid-1",
        listed_at=None,
        publish_status="confirmed",
    )
    assert row["status"] == "confirmed"
    assert row["goofish_product_id"] == "pid-1"
    assert row["listed_at"] is None


class _Wins:
    def __init__(self, card: WonCard) -> None:
        self._card = card

    def list_wins(self):
        return [self._card]

    def get_win(self, external_id: str):
        return self._card if external_id == self._card.external_id else None
