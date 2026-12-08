from pathlib import Path

from katao_xianyu.domain.models import PublishRecord, PublishStatus
from katao_xianyu.infrastructure.json_listing_state import JsonListingStateStore


def test_json_listing_state_roundtrip(tmp_path: Path):
    path = tmp_path / "listing-state.json"
    store = JsonListingStateStore(path)
    store.upsert(
        PublishRecord(
            external_id="1",
            status=PublishStatus.LISTED,
            goofish_product_id="g1",
            title="t",
            price_fen=100,
        )
    )
    assert store.is_listed("1")
    got = store.get("1")
    assert got is not None
    assert got.goofish_product_id == "g1"
    assert store.list_records()[0].external_id == "1"
    assert store.has_product("1")
    assert not store.has_product("missing")


def test_old_state_file_defaults_new_aging_fields(tmp_path: Path):
    path = tmp_path / "listing-state.json"
    path.write_text(
        '{"records": {"9": {"status": "listed", "goofish_product_id": "p", "price_fen": 15000}}}',
        encoding="utf-8",
    )
    got = JsonListingStateStore(path).get("9")
    assert got is not None
    assert got.status == PublishStatus.LISTED
    assert got.price_tier == 0
    assert got.repricing_frozen is False
    assert got.listed_at == ""
    assert got.current_price_fen == 0
    assert got.cost_fen == 0
