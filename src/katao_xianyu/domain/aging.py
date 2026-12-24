"""Pure aging rules: tiers, down-shelf, and order freeze. No I/O."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

try:
    SHANGHAI = ZoneInfo("Asia/Shanghai")
except ZoneInfoNotFoundError:
    # Asia/Shanghai has been fixed UTC+8 with no DST since 1991.
    SHANGHAI = timezone(timedelta(hours=8), name="Asia/Shanghai")

# goofish-api 0.0.6 OrderStatus
ORDER_PENDING_PAYMENT = 11
ORDER_PENDING_SHIPMENT = 12
ORDER_SHIPPED = 21
ORDER_SUCCESS = 22
ORDER_REFUNDED = 23
ORDER_CLOSED = 24

ACTIVE_ORDER_STATUSES = frozenset(
    {
        ORDER_PENDING_PAYMENT,
        ORDER_PENDING_SHIPMENT,
        ORDER_SHIPPED,
        ORDER_SUCCESS,
    }
)
SOLD_ORDER_STATUSES = frozenset({ORDER_SHIPPED, ORDER_SUCCESS})

_FREEZE_PRIORITY = (
    ORDER_SUCCESS,
    ORDER_SHIPPED,
    ORDER_PENDING_SHIPMENT,
    ORDER_PENDING_PAYMENT,
)
_FREEZE_REASON = {
    ORDER_PENDING_PAYMENT: "order_pending_payment",
    ORDER_PENDING_SHIPMENT: "order_paid",
    ORDER_SHIPPED: "order_shipped",
    ORDER_SUCCESS: "order_success",
}

_PRODUCT_KEYS = ("product_id", "productId", "goods_id")
_ITEM_KEYS = ("item_id", "xy_item_id", "xianyu_item_id", "idle_item_id")
_OUTER_KEYS = ("outer_id", "outerId")
_STATUS_KEYS = ("order_status", "orderStatus", "status")


def ensure_shanghai(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        return moment.replace(tzinfo=SHANGHAI)
    return moment.astimezone(SHANGHAI)


def format_shanghai(moment: datetime | None = None) -> str:
    current = ensure_shanghai(moment or datetime.now(SHANGHAI))
    return current.isoformat(timespec="seconds")


def parse_shanghai(value: str) -> datetime | None:
    text = (value or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return ensure_shanghai(parsed)


def elapsed_hours(listed_at: datetime, now: datetime) -> float:
    delta = ensure_shanghai(now) - ensure_shanghai(listed_at)
    return delta.total_seconds() / 3600.0


def due_tier(elapsed_h: float, interval_hours: float) -> int:
    if interval_hours <= 0:
        raise ValueError("interval_hours must be positive")
    if elapsed_h < interval_hours:
        return 0
    return int(elapsed_h // interval_hours)


def should_down_shelf(elapsed_h: float, down_shelf_hours: float) -> bool:
    return elapsed_h >= down_shelf_hours


def hours_as_timedelta(hours: float) -> timedelta:
    return timedelta(seconds=hours * 3600.0)


@dataclass(frozen=True)
class NormalizedOrder:
    product_ids: frozenset[str]
    item_ids: frozenset[str]
    outer_ids: frozenset[str]
    status: int | None
    has_linkage: bool


@dataclass(frozen=True)
class FreezeDecision:
    freeze: bool
    reason: str
    sold: bool
    inconclusive: bool


def _as_id(value: Any) -> str:
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, (list, dict)):
        return ""
    text = str(value).strip()
    if not text or text.lower() in {"none", "null"}:
        return ""
    return text


def _walk(node: Any):
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _walk(value)
    elif isinstance(node, list):
        for value in node:
            yield from _walk(value)


def _status_of(raw: dict[str, Any]) -> int | None:
    for blob in _walk(raw):
        for key in _STATUS_KEYS:
            if key not in blob:
                continue
            value = blob[key]
            if isinstance(value, bool) or value in (None, ""):
                continue
            try:
                return int(value)
            except (TypeError, ValueError):
                continue
    return None


def normalize_order(raw: dict[str, Any]) -> NormalizedOrder:
    products: set[str] = set()
    items: set[str] = set()
    outers: set[str] = set()
    for blob in _walk(raw):
        for key in _PRODUCT_KEYS:
            found = _as_id(blob.get(key)) if key in blob else ""
            if found:
                products.add(found)
        for key in _ITEM_KEYS:
            found = _as_id(blob.get(key)) if key in blob else ""
            if found:
                items.add(found)
        for key in _OUTER_KEYS:
            found = _as_id(blob.get(key)) if key in blob else ""
            if found:
                outers.add(found)
    return NormalizedOrder(
        product_ids=frozenset(products),
        item_ids=frozenset(items),
        outer_ids=frozenset(outers),
        status=_status_of(raw),
        has_linkage=bool(products or items or outers),
    )


def orders_lack_linkage(orders: list[NormalizedOrder]) -> bool:
    """Non-empty list whose rows cannot be tied to a product at all."""
    return bool(orders) and not any(order.has_linkage for order in orders)


def related_orders(
    orders: list[NormalizedOrder],
    *,
    goofish_product_id: str,
    xianyu_item_id: str,
    external_id: str,
) -> list[NormalizedOrder]:
    product = (goofish_product_id or "").strip()
    item = (xianyu_item_id or "").strip()
    outer = (external_id or "").strip()
    matched: list[NormalizedOrder] = []
    for order in orders:
        if product and product in order.product_ids:
            matched.append(order)
        elif item and item in order.item_ids:
            matched.append(order)
        elif outer and outer in order.outer_ids:
            matched.append(order)
    return matched


def decide_freeze(related: list[NormalizedOrder]) -> FreezeDecision:
    if any(order.status is None for order in related):
        return FreezeDecision(freeze=False, reason="", sold=False, inconclusive=True)
    active = [order.status for order in related if order.status in ACTIVE_ORDER_STATUSES]
    if not active:
        return FreezeDecision(freeze=False, reason="", sold=False, inconclusive=False)
    chosen = next(status for status in _FREEZE_PRIORITY if status in active)
    return FreezeDecision(
        freeze=True,
        reason=_FREEZE_REASON[chosen],
        sold=chosen in SOLD_ORDER_STATUSES,
        inconclusive=False,
    )


def unix_seconds(moment: datetime) -> int:
    return int(ensure_shanghai(moment).astimezone(timezone.utc).timestamp())
