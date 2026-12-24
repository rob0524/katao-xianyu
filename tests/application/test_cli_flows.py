import argparse
import json
from pathlib import Path

from katao_xianyu.application.build_draft import PricingConfig
from katao_xianyu.application.prepare_listing_image import PreparedListingImage
from katao_xianyu.application.publish_listing import ShopPublishConfig
from katao_xianyu.application.scan_aging import AgingPolicy
from katao_xianyu.domain.listing_copy import goofish_len
from katao_xianyu.domain.models import PublishRecord, PublishStatus
from katao_xianyu.infrastructure.json_listing_drafts import JsonListingDraftsStore
from katao_xianyu.infrastructure.json_listing_state import JsonListingStateStore
from katao_xianyu.infrastructure.oss_image_host import OssImageHostConfig
from katao_xianyu.infrastructure.settings import Settings
from katao_xianyu.interfaces import cli


def _settings(tmp_path: Path) -> Settings:
    return Settings(
        goofish_app_key="k",
        goofish_app_secret="s",
        goofish_debug=False,
        shop=ShopPublishConfig(
            user_name="shop",
            province=1,
            city=1,
            district=1,
            express_fee_fen=0,
            sp_biz_type=28,
            channel_cat_id="cat",
        ),
        pricing=PricingConfig(markup_ratio=1.5),
        results_dir=tmp_path / "results",
        runs_dir=tmp_path / "runs",
        listing_state_path=tmp_path / "state" / "listing-state.json",
        listing_drafts_path=tmp_path / "state" / "listing-drafts.json",
        crops_dir=tmp_path / "state" / "crops",
        image_oss=OssImageHostConfig(
            endpoint="https://oss.example.com",
            bucket="b",
            access_key="ak",
            secret_key="sk",
            public_base_url="https://cdn.example.com",
        ),
        image_oss_key_prefix="crops/",
        aging=AgingPolicy(),
    )


def test_create_unpublished_supports_backfill_and_no_publish_status(
    tmp_path: Path, monkeypatch, capsys
):
    settings = _settings(tmp_path)
    wall = JsonListingDraftsStore(settings.listing_drafts_path)
    wall.upsert(
        {
            "item_id": "153189819",
            "batch": "BACKFILL",
            "source": "backfill",
            "player": "达洛特",
            "auction_title": "2026 Topps Finest 签字蓝折 24/150",
            "title": "2026 Topps Finest 达洛特 签字 蓝折 /150",
            "content": "【商品说明】\n球员：达洛特\n",
            "deal_price_yuan": 75.0,
            "xianyu_price_yuan": 112.5,
            "image_url": "https://cdn.example.com/153189819.jpg",
            "crop_path": str(tmp_path / "153189819.jpg"),
            "status": "ready",
            "goofish_product_id": None,
            "listed_at": None,
        }
    )

    class _FakePrep:
        def execute(self, external_id, *, require_public_url=False, source_url=None):
            assert source_url == "https://images.cardhobby.com/153189819.jpg"
            return PreparedListingImage(
                external_id=external_id,
                source_url=source_url,
                local_path=tmp_path / "153189819.jpg",
                public_url="https://cdn.example.com/crops/153189819.jpg",
            )

    class _FakeItemPage:
        def fetch_main_image_url(self, item_id: str) -> str:
            return f"https://images.cardhobby.com/{item_id}.jpg"

    class _FakeGateway:
        def __init__(self) -> None:
            self.payloads = []

        def create_product(self, payload):
            print("NOISY SDK SECRET TOKEN OUTPUT")
            self.payloads.append(payload)
            return {"code": 0, "msg": "OK", "data": {"product_id": "pid-bf"}}

        def publish_product(self, **kwargs):
            raise AssertionError("should not publish when --no-publish is set")

    fake_gateway = _FakeGateway()
    fake_page = _FakeItemPage()
    wins_orig, state_orig, _ = cli._compose(settings)
    monkeypatch.setattr(cli, "_compose", lambda s, **kw: (wins_orig, state_orig, fake_page))
    monkeypatch.setattr(
        cli,
        "_compose_image_prep",
        lambda s, **kw: (wins_orig, _FakePrep(), fake_page),
    )
    monkeypatch.setattr(cli, "_require_goofish", lambda s: fake_gateway)

    args = argparse.Namespace(
        id="153189819",
        title=None,
        content=None,
        price_yuan=None,
        title_prefix="[测试]",
        no_publish=True,
        force=False,
        force_crop=False,
    )
    code = cli.cmd_create_unpublished(args, settings)
    assert code == 0
    stdout = capsys.readouterr().out
    assert "SECRET TOKEN" not in stdout
    out = json.loads(stdout)
    assert out["ok"] is True
    assert out["status"] == "confirmed"
    assert out["wall_draft"]["status"] == "confirmed"
    assert out["wall_draft"]["source"] == "backfill"
    submitted_title = fake_gateway.payloads[0]["publish_shop"][0]["title"]
    assert submitted_title.startswith("[测试]")
    assert goofish_len(submitted_title) <= 60


def test_cmd_scan_aging_swallows_sdk_stdout(tmp_path: Path, monkeypatch, capsys):
    settings = _settings(tmp_path)
    state = JsonListingStateStore(settings.listing_state_path)
    state.upsert(
        PublishRecord(
            external_id="153912665",
            status=PublishStatus.LISTED,
            goofish_product_id="pid-1",
            price_fen=15000,
            hammer_fen=10000,
            initial_price_fen=15000,
            current_price_fen=15000,
            cost_fen=10000,
            listed_at="2026-12-01T10:00:00+08:00",
        )
    )

    class _NoisyGateway:
        def get_order_list(self, **kwargs):
            print("SDK DEBUG LEAK")
            return {"code": 0, "msg": "OK", "data": {"list": []}}

        def get_product_detail(self, product_id):
            print("SDK DEBUG LEAK 2")
            return {"code": 0, "msg": "OK", "data": {"sale_status": 2}}

        def edit_product_price(self, product_id, *, price, stock=None):
            return {"code": 0, "msg": "OK", "data": {}}

    monkeypatch.setattr(cli, "_require_goofish", lambda s: _NoisyGateway())
    args = argparse.Namespace(dry_run=True, id="", now="2026-12-03T10:00:00+08:00")
    code = cli.cmd_scan_aging(args, settings)
    assert code == 0
    stdout = capsys.readouterr().out
    assert "SDK DEBUG LEAK" not in stdout
    parsed = json.loads(stdout)
    assert parsed["ok"] is True
    assert parsed["repriced"][0]["to_fen"] == 13500
