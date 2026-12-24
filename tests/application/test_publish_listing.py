from katao_xianyu.application.publish_listing import PublishListing, ShopPublishConfig
from katao_xianyu.domain.models import ListingDraft, PublishRecord, PublishStatus


class _FakeState:
    def __init__(self) -> None:
        self.records: dict[str, PublishRecord] = {}

    def get(self, external_id: str):
        return self.records.get(external_id)

    def upsert(self, record: PublishRecord) -> None:
        self.records[record.external_id] = record

    def list_records(self):
        return list(self.records.values())

    def is_listed(self, external_id: str) -> bool:
        r = self.records.get(external_id)
        return bool(r and r.status == PublishStatus.LISTED)


class _FakeGoofish:
    def __init__(self, create_response, publish_response=None):
        self.create_response = create_response
        self.publish_response = publish_response or {"code": 0, "msg": "OK", "data": {}}
        self.edit_price_response = {"code": 0, "msg": "OK", "data": {}}
        self.create_calls = []
        self.publish_calls = []
        self.edit_price_calls = []

    def get_authorize_list(self):
        return {}

    def list_categories(self, **kwargs):
        return {}

    def create_product(self, product_data):
        self.create_calls.append(product_data)
        return self.create_response

    def publish_product(self, *, product_id, user_names, specify_publish_time=None, notify_url=None):
        self.publish_calls.append(
            {
                "product_id": product_id,
                "user_names": list(user_names),
                "specify_publish_time": specify_publish_time,
                "notify_url": notify_url,
            }
        )
        return self.publish_response

    def edit_product_price(self, product_id, *, price, stock=None):
        self.edit_price_calls.append({"product_id": product_id, "price": price, "stock": stock})
        return self.edit_price_response


def _draft() -> ListingDraft:
    return ListingDraft(
        external_id="1",
        source_task="t",
        title="Hello",
        content="desc here ok",
        image_urls=("https://cdn.example.com/crops/1.jpg",),
        price_fen=1000,
        cost_fen=800,
        auction_title="auction",
        outer_id="1",
    )


def _shop() -> ShopPublishConfig:
    return ShopPublishConfig(
        user_name="shop",
        province=1,
        city=1,
        district=1,
        express_fee_fen=0,
        sp_biz_type=28,
        channel_cat_id="cat",
    )


def test_publish_success_creates_then_shelves():
    state = _FakeState()
    gf = _FakeGoofish({"code": 0, "msg": "OK", "data": {"product_id": "pid-9"}})
    result = PublishListing(gf, state, _shop()).execute(_draft())
    assert result.ok
    assert result.record.status == PublishStatus.LISTED
    assert result.record.goofish_product_id == "pid-9"
    assert len(gf.create_calls) == 1
    assert gf.publish_calls == [
        {
            "product_id": "pid-9",
            "user_names": ["shop"],
            "specify_publish_time": None,
            "notify_url": None,
        }
    ]


def test_no_publish_leaves_confirmed_pending_shelf():
    state = _FakeState()
    gf = _FakeGoofish({"code": 0, "msg": "OK", "data": {"product_id": "pid-9"}})
    result = PublishListing(gf, state, _shop()).execute(_draft(), publish_now=False)
    assert result.ok
    assert result.record.status == PublishStatus.CONFIRMED
    assert result.record.goofish_product_id == "pid-9"
    assert gf.publish_calls == []


def test_publish_stringish_error_dict_not_listed():
    state = _FakeState()
    gf = _FakeGoofish({"code": 500, "msg": "fail"})
    result = PublishListing(gf, state, _shop()).execute(_draft())
    assert not result.ok
    assert result.record.status == PublishStatus.PUBLISH_FAILED
    assert gf.publish_calls == []


def test_publish_code_ok_without_id_fails():
    state = _FakeState()
    gf = _FakeGoofish({"code": 0, "msg": "OK", "data": {}})
    result = PublishListing(gf, state, _shop()).execute(_draft())
    assert not result.ok
    assert result.record.status == PublishStatus.PUBLISH_FAILED


def test_create_ok_but_publish_fails_keeps_product_id():
    state = _FakeState()
    gf = _FakeGoofish(
        {"code": 0, "msg": "OK", "data": {"product_id": "pid-9"}},
        publish_response={"code": 500, "msg": "shelf denied"},
    )
    result = PublishListing(gf, state, _shop()).execute(_draft())
    assert not result.ok
    assert result.record.status == PublishStatus.PUBLISH_FAILED
    assert result.record.goofish_product_id == "pid-9"
    assert "shelf denied" in result.record.error


def test_publish_failed_with_product_id_retries_publish_only():
    state = _FakeState()
    state.upsert(
        PublishRecord(
            external_id="1",
            status=PublishStatus.PUBLISH_FAILED,
            goofish_product_id="pid-9",
            title="Hello",
            price_fen=1000,
        )
    )
    gf = _FakeGoofish({"code": 0, "msg": "OK", "data": {"product_id": "other"}})
    result = PublishListing(gf, state, _shop()).execute(_draft())
    assert result.ok
    assert result.reused
    assert gf.create_calls == []
    assert len(gf.publish_calls) == 1
    assert result.record.status == PublishStatus.LISTED
    assert result.record.goofish_product_id == "pid-9"
    assert result.record.listed_at.endswith("+08:00")
    assert result.record.price_tier == 0
    assert result.record.current_price_fen == 1000
    assert result.record.hammer_fen == 800


def test_confirmed_with_product_id_does_not_create():
    state = _FakeState()
    state.upsert(
        PublishRecord(
            external_id="1",
            status=PublishStatus.CONFIRMED,
            goofish_product_id="pid-keep",
            price_fen=1000,
        )
    )
    gf = _FakeGoofish({"code": 0, "msg": "OK", "data": {"product_id": "new"}})
    result = PublishListing(gf, state, _shop()).execute(_draft())
    assert result.ok
    assert gf.create_calls == []
    assert gf.publish_calls[0]["product_id"] == "pid-keep"


def test_force_still_does_not_create_when_product_exists():
    state = _FakeState()
    state.upsert(
        PublishRecord(
            external_id="1",
            status=PublishStatus.LISTED,
            goofish_product_id="pid-9",
            price_fen=1000,
        )
    )
    gf = _FakeGoofish({"code": 0, "msg": "OK", "data": {"product_id": "new"}})
    result = PublishListing(gf, state, _shop()).execute(_draft(), force=True)
    assert result.ok
    assert result.reused
    assert gf.create_calls == []
    assert gf.publish_calls == []


def test_sold_record_blocks_republish():
    state = _FakeState()
    state.upsert(
        PublishRecord(
            external_id="1",
            status=PublishStatus.SOLD,
            goofish_product_id="pid-sold",
            price_fen=1000,
        )
    )
    gf = _FakeGoofish({"code": 0, "msg": "OK", "data": {"product_id": "new"}})
    result = PublishListing(gf, state, _shop()).execute(_draft(), force=True)
    assert not result.ok
    assert result.record.status == PublishStatus.SOLD
    assert gf.create_calls == []
    assert gf.publish_calls == []


def test_down_shelved_relist_resets_aging_and_updates_price():
    state = _FakeState()
    state.upsert(
        PublishRecord(
            external_id="1",
            status=PublishStatus.DOWN_SHELVED,
            goofish_product_id="pid-old",
            price_fen=800,
            current_price_fen=800,
            hammer_fen=800,
            cost_fen=800,
            price_tier=3,
            listed_at="2026-12-01T10:00:00+08:00",
            down_shelved_at="2026-12-08T10:00:00+08:00",
        )
    )
    gf = _FakeGoofish({"code": 0, "msg": "OK", "data": {"product_id": "new"}})
    result = PublishListing(gf, state, _shop()).execute(_draft())
    assert result.ok
    assert result.reused
    assert gf.create_calls == []
    assert gf.edit_price_calls == [{"product_id": "pid-old", "price": 1000, "stock": None}]
    assert len(gf.publish_calls) == 1
    assert result.record.status == PublishStatus.LISTED
    assert result.record.price_tier == 0
    assert result.record.down_shelved_at == ""
    assert result.record.listed_at != "2026-12-01T10:00:00+08:00"
    assert result.record.current_price_fen == 1000
