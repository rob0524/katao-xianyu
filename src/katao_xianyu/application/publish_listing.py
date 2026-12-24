from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from katao_xianyu.application.ports import GoofishPort, ListingStateStore
from katao_xianyu.domain.aging import format_shanghai
from katao_xianyu.domain.listing_copy import validate_listing_copy
from katao_xianyu.domain.models import ListingDraft, PublishRecord, PublishStatus

_MANUAL_CONFIRM = "needs_manual_confirmation"


@dataclass(frozen=True)
class ChannelPropertyValue:
    """Goofish channel_pv item (e.g. 成色=品相完好无瑕疵)."""

    property_id: str
    property_name: str
    value_id: str
    value_name: str

    def to_api(self) -> dict[str, str]:
        return {
            "property_id": self.property_id,
            "property_name": self.property_name,
            "value_id": self.value_id,
            "value_name": self.value_name,
        }


@dataclass(frozen=True)
class ShopPublishConfig:
    user_name: str
    province: int
    city: int
    district: int
    express_fee_fen: int
    sp_biz_type: int
    channel_cat_id: str
    item_biz_type: int = 2
    stock: int = 1
    channel_pv: tuple[ChannelPropertyValue, ...] = ()


@dataclass(frozen=True)
class PublishResult:
    ok: bool
    record: PublishRecord
    raw_response: Any = None
    reused: bool = False
    note: str = ""


def draft_to_product_payload(
    draft: ListingDraft,
    shop: ShopPublishConfig,
    *,
    title_prefix: str = "",
) -> dict[str, Any]:
    title = f"{title_prefix}{draft.title}" if title_prefix else draft.title
    if not draft.image_urls:
        raise ValueError("draft has no image_urls; Goofish requires public image URLs")
    if not shop.channel_cat_id:
        raise ValueError("GOOFISH_CHANNEL_CAT_ID is empty; run probe categories first")
    if not shop.user_name:
        raise ValueError("GOOFISH_SHOP_USER is empty")
    # publish_shop.title ≤60 (CJK=2); fail before API.
    validate_listing_copy(title, draft.content)

    payload: dict[str, Any] = {
        "item_biz_type": shop.item_biz_type,
        "sp_biz_type": shop.sp_biz_type,
        "channel_cat_id": shop.channel_cat_id,
        "price": draft.price_fen,
        "express_fee": shop.express_fee_fen,
        "stock": shop.stock,
        "outer_id": draft.outer_id or draft.external_id,
        "stuff_status": draft.stuff_status,
        "publish_shop": [
            {
                "user_name": shop.user_name,
                "province": shop.province,
                "city": shop.city,
                "district": shop.district,
                "title": title,
                "content": draft.content,
                "images": list(draft.image_urls),
            }
        ],
    }
    if shop.channel_pv:
        payload["channel_pv"] = [item.to_api() for item in shop.channel_pv]
    return payload


def _now_iso() -> str:
    return format_shanghai()


def _extract_product_id(response: Any) -> str:
    if response is None:
        return ""
    if isinstance(response, dict):
        data = response.get("data") if "data" in response else response
        if isinstance(data, dict):
            for key in ("product_id", "id", "item_id", "productId"):
                if data.get(key) is not None:
                    return str(data[key])
        if response.get("product_id") is not None:
            return str(response["product_id"])
    return ""


def _response_ok(raw: Any) -> tuple[bool, str]:
    if not isinstance(raw, dict):
        return False, f"unexpected response type: {type(raw).__name__}"
    code_ok = raw.get("code") in (0, "0")
    msg = str(raw.get("msg") or "")
    if code_ok:
        return True, msg
    return False, msg or str(raw)


def _rows_from_response(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, dict):
        return []
    data = raw.get("data")
    if isinstance(data, list):
        return [row for row in data if isinstance(row, dict)]
    if isinstance(data, dict):
        for key in ("list", "records", "items", "products"):
            rows = data.get(key)
            if isinstance(rows, list):
                return [row for row in rows if isinstance(row, dict)]
    return []


def _product_matches(row: dict[str, Any], *, outer_id: str, title: str) -> bool:
    outer = (outer_id or "").strip()
    wanted_title = (title or "").strip()
    row_outer = str(row.get("outer_id") or row.get("outerId") or "").strip()
    row_title = str(row.get("title") or "").strip()
    if outer and row_outer and row_outer == outer:
        return True
    if wanted_title and row_title and row_title == wanted_title:
        return True
    return False


def _lookup_existing_product(
    goofish: GoofishPort,
    draft: ListingDraft,
) -> tuple[str, bool]:
    """Return (product_id, uncertain). Uncertain means do not create."""
    outer_id = draft.outer_id or draft.external_id
    try:
        raw = goofish.get_product_list(outer_id=outer_id, page_no=1, page_size=50)
    except Exception:
        return "", True
    ok, _msg = _response_ok(raw)
    if not ok:
        return "", True
    rows = _rows_from_response(raw)
    if not rows:
        return "", False
    matched = [
        row
        for row in rows
        if _product_matches(row, outer_id=outer_id, title=draft.title)
    ]
    if len(matched) != 1:
        # A non-empty page that does not identify this card is not proof it is absent
        # when the API ignored outer_id. Treat a single exact hit as found.
        if len(matched) > 1:
            return "", True
        identifiable = any(
            str(row.get("outer_id") or row.get("outerId") or row.get("title") or "").strip()
            for row in rows
        )
        if identifiable:
            return "", False
        return "", True
    product_id = _extract_product_id(matched[0]) or _extract_product_id({"data": matched[0]})
    if not product_id:
        return "", True
    return product_id, False


class PublishListing:
    """Create product via Goofish, optionally shelf immediately (product_publish)."""

    def __init__(
        self,
        goofish: GoofishPort,
        state: ListingStateStore,
        shop: ShopPublishConfig,
    ) -> None:
        self._goofish = goofish
        self._state = state
        self._shop = shop

    def execute(
        self,
        draft: ListingDraft,
        *,
        title_prefix: str = "",
        force: bool = False,
        publish_now: bool = True,
    ) -> PublishResult:
        del force  # an existing product id is never recreated, even with --force
        existing = self._state.get(draft.external_id)
        product_id = (existing.goofish_product_id if existing else "") or ""
        product_id = product_id.strip()
        if product_id:
            assert existing is not None
            return self._continue_with_product(
                draft,
                existing,
                product_id,
                publish_now=publish_now,
                reused=True,
                create_raw=None,
            )

        if existing and existing.status == PublishStatus.PUBLISH_FAILED:
            found, uncertain = _lookup_existing_product(self._goofish, draft)
            if uncertain:
                return self._manual_confirm(draft, existing.error or "create outcome unknown")
            if found:
                return self._continue_with_product(
                    draft,
                    existing,
                    found,
                    publish_now=publish_now,
                    reused=True,
                    create_raw=None,
                )

        payload = draft_to_product_payload(
            draft, self._shop, title_prefix=title_prefix
        )
        try:
            raw = self._goofish.create_product(payload)
        except Exception as exc:  # noqa: BLE001 — surface to state + CLI
            found, uncertain = _lookup_existing_product(self._goofish, draft)
            if uncertain:
                return self._manual_confirm(draft, str(exc))
            if found:
                base = existing or PublishRecord(
                    external_id=draft.external_id,
                    status=PublishStatus.PUBLISH_FAILED,
                    source_task=draft.source_task,
                    title=draft.title,
                    price_fen=draft.price_fen,
                )
                return self._continue_with_product(
                    draft,
                    base,
                    found,
                    publish_now=publish_now,
                    reused=True,
                    create_raw=None,
                )
            record = PublishRecord(
                external_id=draft.external_id,
                status=PublishStatus.PUBLISH_FAILED,
                source_task=draft.source_task,
                title=draft.title,
                price_fen=draft.price_fen,
                error=str(exc),
                updated_at=_now_iso(),
            )
            self._state.upsert(record)
            return PublishResult(ok=False, record=record, raw_response=None)

        create_ok, create_msg = _response_ok(raw)
        product_id = _extract_product_id(raw) if create_ok else ""
        if not (create_ok and product_id):
            error = create_msg or str(raw)
            if create_ok and not product_id:
                error = "success code but missing product id in response"
            record = PublishRecord(
                external_id=draft.external_id,
                status=PublishStatus.PUBLISH_FAILED,
                source_task=draft.source_task,
                title=draft.title,
                price_fen=draft.price_fen,
                error=error,
                updated_at=_now_iso(),
            )
            self._state.upsert(record)
            return PublishResult(ok=False, record=record, raw_response=raw)

        base = existing or PublishRecord(
            external_id=draft.external_id,
            status=PublishStatus.CONFIRMED,
            source_task=draft.source_task,
            title=draft.title,
            price_fen=draft.price_fen,
        )
        return self._continue_with_product(
            draft,
            base,
            product_id,
            publish_now=publish_now,
            reused=False,
            create_raw=raw,
        )

    def _manual_confirm(self, draft: ListingDraft, detail: str) -> PublishResult:
        record = PublishRecord(
            external_id=draft.external_id,
            status=PublishStatus.PUBLISH_FAILED,
            source_task=draft.source_task,
            title=draft.title,
            price_fen=draft.price_fen,
            error=f"{_MANUAL_CONFIRM}: {detail}",
            updated_at=_now_iso(),
        )
        self._state.upsert(record)
        return PublishResult(ok=False, record=record, raw_response=None)

    def _stamp_listing(
        self,
        record: PublishRecord,
        draft: ListingDraft,
        now: str,
        *,
        reset_aging: bool = False,
    ) -> None:
        if reset_aging:
            record.listed_at = now
            record.hammer_fen = record.hammer_fen or draft.cost_fen
            record.initial_price_fen = draft.price_fen
            record.current_price_fen = draft.price_fen
            record.price_fen = draft.price_fen
            record.price_tier = 0
            record.last_repriced_at = ""
            record.repricing_frozen = False
            record.frozen_reason = ""
            record.down_shelved_at = ""
            if record.cost_fen <= 0:
                record.cost_fen = record.hammer_fen or draft.cost_fen
            return
        record.listed_at = record.listed_at or now
        record.hammer_fen = record.hammer_fen or draft.cost_fen
        record.initial_price_fen = record.initial_price_fen or draft.price_fen
        record.current_price_fen = record.current_price_fen or draft.price_fen
        record.price_fen = record.current_price_fen or draft.price_fen
        if record.cost_fen <= 0:
            record.cost_fen = record.hammer_fen or draft.cost_fen

    def _continue_with_product(
        self,
        draft: ListingDraft,
        existing: PublishRecord,
        product_id: str,
        *,
        publish_now: bool,
        reused: bool,
        create_raw: Any,
    ) -> PublishResult:
        note = "已存在商品 ID，改为复用" if reused else ""
        if existing.status == PublishStatus.SOLD:
            return PublishResult(
                ok=False,
                record=existing,
                raw_response=None,
                reused=True,
                note="商品已标记售出，禁止重复上架",
            )
        if existing.status == PublishStatus.LISTED:
            return PublishResult(
                ok=True, record=existing, raw_response=None, reused=True, note=note
            )
        relisting_down_shelved = existing.status == PublishStatus.DOWN_SHELVED
        if not publish_now:
            record = PublishRecord(
                external_id=draft.external_id,
                status=PublishStatus.CONFIRMED,
                source_task=draft.source_task or existing.source_task,
                goofish_product_id=product_id,
                xianyu_item_id=existing.xianyu_item_id,
                title=draft.title or existing.title,
                price_fen=draft.price_fen or existing.price_fen,
                error="",
                updated_at=_now_iso(),
                listed_at="" if relisting_down_shelved else existing.listed_at,
                hammer_fen=existing.hammer_fen or draft.cost_fen,
                initial_price_fen=draft.price_fen if relisting_down_shelved else (existing.initial_price_fen or draft.price_fen),
                current_price_fen=draft.price_fen if relisting_down_shelved else (existing.current_price_fen or draft.price_fen),
                cost_fen=existing.cost_fen or draft.cost_fen,
                price_tier=0 if relisting_down_shelved else existing.price_tier,
                last_repriced_at="" if relisting_down_shelved else existing.last_repriced_at,
                repricing_frozen=False if relisting_down_shelved else existing.repricing_frozen,
                frozen_reason="" if relisting_down_shelved else existing.frozen_reason,
                last_order_check_at=existing.last_order_check_at,
                down_shelved_at="" if relisting_down_shelved else existing.down_shelved_at,
            )
            self._state.upsert(record)
            return PublishResult(
                ok=True, record=record, raw_response=create_raw, reused=reused, note=note
            )

        if relisting_down_shelved:
            prev_price = existing.current_price_fen or existing.price_fen
            edit_price = getattr(self._goofish, "edit_product_price", None)
            if callable(edit_price) and draft.price_fen > 0 and draft.price_fen != prev_price:
                try:
                    edit_raw = edit_price(product_id, price=draft.price_fen)
                    edit_ok, edit_msg = _response_ok(edit_raw)
                except Exception as exc:  # noqa: BLE001
                    edit_ok, edit_msg = False, str(exc)
                if not edit_ok:
                    record = self._failed_publish(
                        draft, existing, product_id, f"relist price update failed: {edit_msg}"
                    )
                    return PublishResult(
                        ok=False, record=record, raw_response=None, reused=reused, note=note
                    )

        try:
            pub_raw = self._goofish.publish_product(
                product_id=product_id,
                user_names=[self._shop.user_name],
            )
        except Exception as exc:  # noqa: BLE001
            record = self._failed_publish(draft, existing, product_id, f"{exc}")
            return PublishResult(
                ok=False,
                record=record,
                raw_response={"create": create_raw} if create_raw is not None else None,
                reused=reused,
                note=note,
            )

        pub_ok, pub_msg = _response_ok(pub_raw)
        if not pub_ok:
            record = self._failed_publish(draft, existing, product_id, pub_msg)
            raw_out: Any = {"publish": pub_raw}
            if create_raw is not None:
                raw_out = {"create": create_raw, "publish": pub_raw}
            return PublishResult(
                ok=False, record=record, raw_response=raw_out, reused=reused, note=note
            )

        now = _now_iso()
        record = PublishRecord(
            external_id=draft.external_id,
            status=PublishStatus.LISTED,
            source_task=draft.source_task or existing.source_task,
            goofish_product_id=product_id,
            xianyu_item_id=existing.xianyu_item_id,
            title=draft.title or existing.title,
            price_fen=draft.price_fen,
            error="",
            updated_at=now,
            hammer_fen=existing.hammer_fen,
            initial_price_fen=existing.initial_price_fen,
            current_price_fen=existing.current_price_fen,
            cost_fen=existing.cost_fen,
            price_tier=existing.price_tier,
            last_repriced_at=existing.last_repriced_at,
            repricing_frozen=existing.repricing_frozen,
            frozen_reason=existing.frozen_reason,
            last_order_check_at=existing.last_order_check_at,
            down_shelved_at=existing.down_shelved_at,
            listed_at=existing.listed_at,
        )
        self._stamp_listing(record, draft, now, reset_aging=relisting_down_shelved)
        self._state.upsert(record)
        raw_out = {"publish": pub_raw}
        if create_raw is not None:
            raw_out = {"create": create_raw, "publish": pub_raw}
        return PublishResult(
            ok=True, record=record, raw_response=raw_out, reused=reused, note=note
        )

    def _failed_publish(
        self,
        draft: ListingDraft,
        existing: PublishRecord,
        product_id: str,
        message: str,
    ) -> PublishRecord:
        record = PublishRecord(
            external_id=draft.external_id,
            status=PublishStatus.PUBLISH_FAILED,
            source_task=draft.source_task or existing.source_task,
            goofish_product_id=product_id,
            xianyu_item_id=existing.xianyu_item_id,
            title=draft.title or existing.title,
            price_fen=draft.price_fen or existing.price_fen,
            error=f"created ok but publish failed: {message}",
            updated_at=_now_iso(),
            hammer_fen=existing.hammer_fen or draft.cost_fen,
            initial_price_fen=existing.initial_price_fen or draft.price_fen,
            current_price_fen=existing.current_price_fen or draft.price_fen,
            cost_fen=existing.cost_fen or draft.cost_fen,
            price_tier=existing.price_tier,
        )
        self._state.upsert(record)
        return record
