import json
from datetime import timedelta
from pathlib import Path

from katao_xianyu.application.scan_aging import AgingPolicy, ScanAging
from katao_xianyu.domain.aging import format_shanghai, parse_shanghai
from katao_xianyu.domain.models import PublishRecord, PublishStatus
from katao_xianyu.infrastructure.json_listing_state import JsonListingStateStore


class _Orders:
    def __init__(self, orders=None, error: Exception | None = None):
        self.orders = orders or []
        self.error = error
        self.price_calls = []
        self.down_calls = []
        self.price_response = {"code": 0, "msg": "OK", "data": {}}
        self.down_response = {"code": 0, "msg": "OK", "data": {}}

    def get_order_list(self, **kwargs):
        if self.error:
            raise self.error
        return {"code": 0, "msg": "OK", "data": {"list": list(self.orders)}}

    def get_product_detail(self, product_id):
        return {"code": 0, "msg": "OK", "data": {"sale_status": 2, "product_id": product_id}}

    def edit_product_price(self, product_id, *, price, stock=None):
        self.price_calls.append({"product_id": product_id, "price": price, "stock": stock})
        return self.price_response

    def down_shelf_product(self, product_id):
        self.down_calls.append(product_id)
        return self.down_response


def _listed(**overrides) -> PublishRecord:
    listed_at = format_shanghai(parse_shanghai("2026-12-01T10:00:00+08:00"))
    record = PublishRecord(
        external_id="153912665",
        status=PublishStatus.LISTED,
        goofish_product_id="pid-1",
        price_fen=15000,
        hammer_fen=10000,
        initial_price_fen=15000,
        current_price_fen=15000,
        cost_fen=10000,
        price_tier=0,
        listed_at=listed_at,
    )
    for key, value in overrides.items():
        setattr(record, key, value)
    return record


def _run(store, orders, now_offset_hours, policy=None, dry_run=False):
    start = parse_shanghai("2026-12-01T10:00:00+08:00")
    assert start is not None
    scanner = ScanAging(orders, store, policy or AgingPolicy())
    return scanner.execute(
        now=start + timedelta(hours=now_offset_hours),
        dry_run=dry_run,
    )


def test_discount_at_48h(tmp_path: Path):
    store = JsonListingStateStore(tmp_path / "state.json")
    store.upsert(_listed())
    api = _Orders()
    result = _run(store, api, 48)
    assert result.ok
    assert api.price_calls == [{"product_id": "pid-1", "price": 13500, "stock": None}]
    saved = store.get("153912665")
    assert saved is not None
    assert saved.current_price_fen == 13500
    assert saved.price_fen == 13500
    assert saved.price_tier == 1
    assert saved.last_repriced_at.endswith("+08:00")


def test_before_48h_does_not_reprice(tmp_path: Path):
    store = JsonListingStateStore(tmp_path / "state.json")
    store.upsert(_listed())
    api = _Orders()
    result = _run(store, api, 47 + 59 / 60)
    assert result.ok
    assert api.price_calls == []
    assert store.get("153912665").current_price_fen == 15000


def test_second_step_at_96h(tmp_path: Path):
    store = JsonListingStateStore(tmp_path / "state.json")
    store.upsert(_listed(current_price_fen=13500, price_fen=13500, price_tier=1))
    api = _Orders()
    _run(store, api, 96)
    assert api.price_calls[0]["price"] == 12150
    assert store.get("153912665").price_tier == 2


def test_same_window_second_scan_does_not_reprice(tmp_path: Path):
    store = JsonListingStateStore(tmp_path / "state.json")
    store.upsert(_listed())
    api = _Orders()
    _run(store, api, 48)
    _run(store, api, 48)
    assert len(api.price_calls) == 1
    assert store.get("153912665").price_tier == 1


def test_catch_up_missed_tiers_in_one_call(tmp_path: Path):
    store = JsonListingStateStore(tmp_path / "state.json")
    store.upsert(_listed())
    api = _Orders()
    _run(store, api, 100)
    assert len(api.price_calls) == 1
    assert api.price_calls[0]["price"] == 12150
    assert store.get("153912665").price_tier == 2


def test_floor_stops_further_discounts(tmp_path: Path):
    store = JsonListingStateStore(tmp_path / "state.json")
    store.upsert(
        _listed(
            price_fen=12000,
            initial_price_fen=12000,
            current_price_fen=12000,
            hammer_fen=10000,
            cost_fen=10000,
        )
    )
    api = _Orders()
    _run(store, api, 48)
    assert store.get("153912665").current_price_fen == 10800
    _run(store, api, 96)
    assert store.get("153912665").current_price_fen == 10000
    calls = len(api.price_calls)
    _run(store, api, 144)
    assert len(api.price_calls) == calls
    assert store.get("153912665").price_tier == 3
    assert store.get("153912665").current_price_fen == 10000


def test_cost_floor_extra_raises_floor(tmp_path: Path):
    store = JsonListingStateStore(tmp_path / "state.json")
    store.upsert(_listed(current_price_fen=12000, price_fen=12000, initial_price_fen=12000))
    api = _Orders()
    policy = AgingPolicy(cost_floor_extra_fen=1500)
    _run(store, api, 48, policy=policy)
    # 12000 * 0.9 = 10800, floor = 10000 + 1500
    assert store.get("153912665").current_price_fen == 11500


def test_down_shelf_at_seven_days(tmp_path: Path):
    store = JsonListingStateStore(tmp_path / "state.json")
    store.upsert(_listed(price_tier=3, current_price_fen=10935, price_fen=10935))
    api = _Orders()
    result = _run(store, api, 168)
    assert api.down_calls == ["pid-1"]
    assert api.price_calls == []
    saved = store.get("153912665")
    assert saved.status == PublishStatus.DOWN_SHELVED
    assert saved.down_shelved_at.endswith("+08:00")
    assert result.down_shelved[0]["external_id"] == "153912665"


def test_not_yet_seven_days_does_not_down_shelf(tmp_path: Path):
    store = JsonListingStateStore(tmp_path / "state.json")
    store.upsert(_listed(price_tier=3, current_price_fen=10935, price_fen=10935))
    api = _Orders()
    _run(store, api, 167)
    assert api.down_calls == []
    assert store.get("153912665").status == PublishStatus.LISTED


def test_down_shelf_failure_keeps_listed(tmp_path: Path):
    store = JsonListingStateStore(tmp_path / "state.json")
    store.upsert(_listed())
    api = _Orders()
    api.down_response = {"code": 500, "msg": "busy"}
    _run(store, api, 168)
    saved = store.get("153912665")
    assert saved.status == PublishStatus.LISTED
    assert "busy" in saved.error
    api.down_response = {"code": 0, "msg": "OK", "data": {}}
    _run(store, api, 168)
    assert store.get("153912665").status == PublishStatus.DOWN_SHELVED


def test_pending_payment_freezes_reprice(tmp_path: Path):
    store = JsonListingStateStore(tmp_path / "state.json")
    store.upsert(_listed())
    api = _Orders([{"order_status": 11, "product_id": "pid-1"}])
    result = _run(store, api, 48)
    assert api.price_calls == []
    saved = store.get("153912665")
    assert saved.repricing_frozen is True
    assert saved.frozen_reason == "order_pending_payment"
    assert result.frozen[0]["reason"] == "order_pending_payment"


def test_paid_order_blocks_down_shelf(tmp_path: Path):
    store = JsonListingStateStore(tmp_path / "state.json")
    store.upsert(_listed())
    api = _Orders([{"order_status": 12, "goods": {"product_id": "pid-1"}}])
    _run(store, api, 168)
    assert api.down_calls == []
    assert api.price_calls == []
    saved = store.get("153912665")
    assert saved.repricing_frozen is True
    assert saved.status == PublishStatus.LISTED


def test_cancelled_order_unfreezes_and_catches_up(tmp_path: Path):
    store = JsonListingStateStore(tmp_path / "state.json")
    store.upsert(
        _listed(
            status=PublishStatus.SOLD,
            repricing_frozen=True,
            frozen_reason="order_paid",
        )
    )
    api = _Orders([{"order_status": 24, "outer_id": "153912665"}])
    _run(store, api, 100)
    saved = store.get("153912665")
    assert saved.repricing_frozen is False
    assert saved.status == PublishStatus.LISTED
    assert saved.price_tier == 2
    assert saved.current_price_fen == 12150
    assert len(api.price_calls) == 1


def test_order_list_failure_changes_nothing(tmp_path: Path):
    store = JsonListingStateStore(tmp_path / "state.json")
    store.upsert(_listed())
    before = (tmp_path / "state.json").read_text(encoding="utf-8")
    api = _Orders(error=RuntimeError("timeout"))
    result = _run(store, api, 48)
    assert result.ok is False
    assert "timeout" in result.error
    assert api.price_calls == []
    assert api.down_calls == []
    assert (tmp_path / "state.json").read_text(encoding="utf-8") == before


def test_dry_run_does_not_write(tmp_path: Path):
    path = tmp_path / "state.json"
    store = JsonListingStateStore(path)
    store.upsert(_listed())
    before = path.read_text(encoding="utf-8")
    api = _Orders()
    result = _run(store, api, 48, dry_run=True)
    assert result.dry_run is True
    assert result.repriced[0]["to_fen"] == 13500
    assert api.price_calls == []
    assert path.read_text(encoding="utf-8") == before


def test_unrecognized_order_rows_abort(tmp_path: Path):
    store = JsonListingStateStore(tmp_path / "state.json")
    store.upsert(_listed())
    api = _Orders([{"order_no": "abc", "order_status": 11}])
    result = _run(store, api, 48)
    assert result.ok is False
    assert api.price_calls == []


def test_settings_defaults(monkeypatch, tmp_path: Path):
    from katao_xianyu.infrastructure import settings as settings_mod

    monkeypatch.setattr(settings_mod, "load_dotenv", lambda *args, **kwargs: None)
    for name in (
        "PRICE_MARKUP_RATIO",
        "REPRICE_INTERVAL_HOURS",
        "REPRICE_DISCOUNT",
        "AGING_DOWN_SHELF_DAYS",
        "COST_FLOOR_EXTRA_FEN",
        "GOOFISH_CONDITION_VALUE_NAME",
    ):
        monkeypatch.delenv(name, raising=False)
    loaded = settings_mod.load_settings(tmp_path / "missing.env")
    assert loaded.pricing.markup_ratio == 1.5
    assert loaded.aging.interval_hours == 48
    assert loaded.aging.discount == 0.9
    assert loaded.aging.down_shelf_hours == 168
    assert loaded.aging.cost_floor_extra_fen == 0
    assert loaded.shop.channel_pv == ()
    json.dumps(loaded.aging.__dict__)


def test_order_list_page_cap_aborts(tmp_path: Path):
    store = JsonListingStateStore(tmp_path / "state.json")
    store.upsert(_listed())

    class _FullPages(_Orders):
        def get_order_list(self, **kwargs):
            return {
                "code": 0,
                "msg": "OK",
                "data": {
                    "list": [
                        {"order_status": 24, "product_id": f"other-{i}"}
                        for i in range(50)
                    ]
                },
            }

    api = _FullPages()
    result = _run(store, api, 48)
    assert result.ok is False
    assert "page cap" in result.error
    assert api.price_calls == []
    assert api.down_calls == []


def test_product_detail_failure_skips_card(tmp_path: Path):
    store = JsonListingStateStore(tmp_path / "state.json")
    store.upsert(_listed())

    class _BrokenDetail(_Orders):
        def get_product_detail(self, product_id):
            raise RuntimeError("network timeout")

    api = _BrokenDetail()
    result = _run(store, api, 48)
    assert result.ok is True
    assert api.price_calls == []
    assert result.skipped == [
        {"external_id": "153912665", "reason": "detail_fetch_failed"}
    ]


def test_scan_aging_syncs_wall_drafts(tmp_path: Path):
    from katao_xianyu.infrastructure.json_listing_drafts import JsonListingDraftsStore

    store = JsonListingStateStore(tmp_path / "state.json")
    store.upsert(_listed())
    wall = JsonListingDraftsStore(tmp_path / "drafts.json")
    wall.upsert(
        {
            "item_id": "153912665",
            "batch": "BAJIAO57",
            "title": "Test",
            "content": "desc",
            "deal_price_yuan": 100.0,
            "xianyu_price_yuan": 150.0,
            "image_url": "https://cdn.example.com/153912665.jpg",
            "crop_path": "state/crops/153912665.jpg",
            "status": "listed",
            "goofish_product_id": "pid-1",
            "listed_at": "2026-12-01T10:00:00+08:00",
        }
    )
    api = _Orders()
    start = parse_shanghai("2026-12-01T10:00:00+08:00")
    assert start is not None
    scanner = ScanAging(api, store, AgingPolicy(), wall_drafts=wall)
    res1 = scanner.execute(now=start + timedelta(hours=48))
    assert res1.ok
    row1 = wall.list_drafts()[0]
    assert row1["xianyu_price_yuan"] == 135.0
    assert row1["price_tier"] == 1
    assert row1["status"] == "listed"

    res2 = scanner.execute(now=start + timedelta(hours=168))
    assert res2.ok
    row2 = wall.list_drafts()[0]
    assert row2["status"] == "down_shelved"
    assert row2["down_shelved_at"].endswith("+08:00")
