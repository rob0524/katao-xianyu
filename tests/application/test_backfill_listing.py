from pathlib import Path

from katao_xianyu.application.backfill_listing import (
    BACKFILL_BATCH,
    BACKFILL_SOURCE,
    BackfillListing,
    apply_player_hint,
)
from katao_xianyu.application.build_draft import PricingConfig
from katao_xianyu.application.write_wall_draft import WallDraftWriter
from katao_xianyu.domain.auction_title_parse import parse_identity_from_auction_title
from katao_xianyu.infrastructure.json_listing_drafts import JsonListingDraftsStore


def test_apply_player_hint_fills_missing_player():
    identity = parse_identity_from_auction_title("2026 Topps Finest 签字蓝折 24/150")
    filled = apply_player_hint(identity, "达洛特")
    assert filled.player_query == "达洛特"
    assert "达洛特" in filled.players
    assert filled.brand == "Topps"
    assert filled.series == "Finest"
    assert filled.print_run == "150" or filled.serial == "24"


def test_apply_player_hint_overrides_wrong_parse():
    """Wall --player must replace parser mistakes like Unique / 传奇签."""
    identity = parse_identity_from_auction_title("2024 Futera Unique 物料 12/20编 铜平行")
    filled = apply_player_hint(identity, "埃拉诺")
    assert filled.player_query == "埃拉诺"
    assert filled.players == ("埃拉诺",)
    assert "Unique" not in filled.players

    kakao = parse_identity_from_auction_title(
        "2026-27 Topps Flagship 德甲旗舰 传奇签 签字"
    )
    filled_kakao = apply_player_hint(kakao, "卡考")
    assert filled_kakao.player_query == "卡考"
    assert filled_kakao.players == ("卡考",)


def test_backfill_writes_ready_row(tmp_path: Path):
    crop = tmp_path / "153189819.jpg"
    crop.write_bytes(b"fake-jpeg")

    class _Prep:
        def execute(self, external_id, *, require_public_url=False, source_url=None):
            from katao_xianyu.application.prepare_listing_image import PreparedListingImage

            assert source_url
            return PreparedListingImage(
                external_id=external_id,
                source_url=source_url,
                local_path=crop,
                public_url="https://cdn.example.com/153189819.jpg",
            )

    class _Images:
        def fetch_main_image_url(self, item_id: str) -> str:
            return f"https://images.cardhobby.com/{item_id}.jpg"

    store = JsonListingDraftsStore(tmp_path / "listing-drafts.json")
    # Seed an existing win draft that must survive upsert of a different id
    store.upsert(
        {
            "item_id": "153912665",
            "batch": "BAJIAO57",
            "title": "keep-me",
            "content": "x",
            "deal_price_yuan": 292,
            "xianyu_price_yuan": 438,
            "image_url": "https://cdn.example.com/keep.jpg",
            "crop_path": "",
            "status": "ready",
            "goofish_product_id": None,
            "listed_at": None,
        }
    )
    backfill = BackfillListing(
        preparer=_Prep(),  # type: ignore[arg-type]
        writer=WallDraftWriter(store),
        pricing=PricingConfig(markup_ratio=1.5),
        item_images=_Images(),
        require_upload=True,
    )
    result = backfill.execute(
        item_id="153189819",
        player="达洛特",
        description="2026 Topps Finest 签字蓝折 24/150",
        cost_yuan=75.0,
    )
    assert result["ok"] is True
    assert "/150" in result["title"]
    assert "24/150" not in result["title"]
    assert "商家编码" not in result["content"]
    drafts = {d["item_id"]: d for d in store.list_drafts()}
    assert "153912665" in drafts
    assert drafts["153912665"]["title"] == "keep-me"
    row = drafts["153189819"]
    assert row["status"] == "ready"
    assert row["batch"] == BACKFILL_BATCH
    assert row["source"] == BACKFILL_SOURCE
    assert row["deal_price_yuan"] == 75.0
    assert row["xianyu_price_yuan"] == 112.5
