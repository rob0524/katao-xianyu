"""Walk listed products: freeze on orders, discount every 48h, down-shelf at 7 days."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable

from katao_xianyu.application.ports import GoofishPort, ListingStateStore
from katao_xianyu.domain.aging import (
    FreezeDecision,
    NormalizedOrder,
    decide_freeze,
    due_tier,
    elapsed_hours,
    ensure_shanghai,
    format_shanghai,
    normalize_order,
    orders_lack_linkage,
    parse_shanghai,
    related_orders,
    should_down_shelf,
    unix_seconds,
)
from katao_xianyu.domain.models import PublishRecord, PublishStatus
from katao_xianyu.domain.pricing import price_after_steps, resolve_floor_fen

_PAGE_SIZE = 50
_MAX_PAGES = 20
_SALE_ON = 2
_SALE_PENDING = 1
_SALE_OFF = 3


@dataclass
class AgingPolicy:
    interval_hours: float = 48
    discount: float = 0.9
    down_shelf_hours: float = 168
    cost_floor_extra_fen: int = 0


@dataclass
class ScanAgingResult:
    ok: bool
    dry_run: bool
    now: str
    scanned: int = 0
    repriced: list[dict[str, Any]] = field(default_factory=list)
    down_shelved: list[dict[str, Any]] = field(default_factory=list)
    frozen: list[dict[str, Any]] = field(default_factory=list)
    skipped: list[dict[str, Any]] = field(default_factory=list)
    failed: list[dict[str, Any]] = field(default_factory=list)
    error: str = ""

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "ok": self.ok,
            "dry_run": self.dry_run,
            "now": self.now,
            "scanned": self.scanned,
            "repriced": self.repriced,
            "down_shelved": self.down_shelved,
            "frozen": self.frozen,
            "skipped": self.skipped,
            "failed": self.failed,
        }
        if self.error:
            payload["error"] = self.error
        return payload


def _api_ok(raw: Any) -> tuple[bool, str]:
    if not isinstance(raw, dict):
        return False, f"unexpected response type: {type(raw).__name__}"
    if raw.get("code") in (0, "0"):
        return True, str(raw.get("msg") or "")
    return False, str(raw.get("msg") or raw)


def _data_dict(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    data = raw.get("data")
    if isinstance(data, dict):
        return data
    return raw


def _rows(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, dict):
        return []
    data = raw.get("data")
    if isinstance(data, list):
        return [row for row in data if isinstance(row, dict)]
    if isinstance(data, dict):
        for key in ("list", "records", "items", "orders", "products"):
            rows = data.get(key)
            if isinstance(rows, list):
                return [row for row in rows if isinstance(row, dict)]
    return []


def _as_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool) or isinstance(value, (list, dict)):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _first_int(data: dict[str, Any], keys: tuple[str, ...]) -> int | None:
    for key in keys:
        if key in data:
            found = _as_int(data.get(key))
            if found is not None:
                return found
    return None


def _first_str(data: dict[str, Any], keys: tuple[str, ...]) -> str:
    for key in keys:
        value = data.get(key)
        if value is None or isinstance(value, (list, dict)) or isinstance(value, bool):
            continue
        text = str(value).strip()
        if text:
            return text
    return ""


class ScanAging:
    def __init__(
        self,
        goofish: GoofishPort,
        state: ListingStateStore,
        policy: AgingPolicy | None = None,
        *,
        sleep: Callable[[], None] | None = None,
        wall_drafts: Any | None = None,
    ) -> None:
        self._goofish = goofish
        self._state = state
        self._policy = policy or AgingPolicy()
        self._sleep = sleep
        self._wall_drafts = wall_drafts

    def execute(
        self,
        *,
        now: datetime,
        dry_run: bool = False,
        external_id: str | None = None,
    ) -> ScanAgingResult:
        moment = ensure_shanghai(now)
        now_text = format_shanghai(moment)
        result = ScanAgingResult(ok=True, dry_run=dry_run, now=now_text)
        records = self._candidates(external_id)
        result.scanned = len(records)
        if not records:
            return result

        try:
            orders = self._load_orders(records, moment)
        except Exception as exc:  # noqa: BLE001 — abort the round, do not reprice
            result.ok = False
            result.error = f"order list failed: {exc}"
            return result

        if orders_lack_linkage(orders):
            result.ok = False
            result.error = (
                "order list has no product linkage fields; "
                "refusing to treat listings as zero-order"
            )
            return result

        locker = getattr(self._state, "exclusive", None)
        if locker is None:
            self._walk(records, orders, moment, now_text, dry_run, result)
            return result
        with locker():
            fresh = self._candidates(external_id)
            result.scanned = len(fresh)
            self._walk(fresh, orders, moment, now_text, dry_run, result)
        return result

    def _candidates(self, external_id: str | None) -> list[PublishRecord]:
        chosen: list[PublishRecord] = []
        for record in self._state.list_records():
            if external_id and record.external_id != external_id:
                continue
            if record.status not in {PublishStatus.LISTED, PublishStatus.SOLD}:
                continue
            chosen.append(record)
        return chosen

    def _load_orders(
        self, records: list[PublishRecord], now: datetime
    ) -> list[NormalizedOrder]:
        earliest = None
        for record in records:
            listed = parse_shanghai(record.listed_at)
            if listed is None:
                continue
            if earliest is None or listed < earliest:
                earliest = listed
        order_time = None
        if earliest is not None:
            order_time = [unix_seconds(earliest), unix_seconds(now)]
        collected: list[dict[str, Any]] = []
        for page in range(1, _MAX_PAGES + 1):
            kwargs: dict[str, Any] = {"page_no": page, "page_size": _PAGE_SIZE}
            if order_time is not None:
                kwargs["order_time"] = order_time
            raw = self._goofish.get_order_list(**kwargs)
            ok, msg = _api_ok(raw)
            if not ok:
                raise RuntimeError(msg or "get_order_list failed")
            rows = _rows(raw)
            collected.extend(rows)
            if len(rows) < _PAGE_SIZE:
                break
        else:
            raise RuntimeError(
                f"order list reached page cap ({_MAX_PAGES * _PAGE_SIZE} rows); "
                "refusing to treat potentially truncated orders as complete"
            )
        return [normalize_order(row) for row in collected]

    def _walk(
        self,
        records: list[PublishRecord],
        orders: list[NormalizedOrder],
        now: datetime,
        now_text: str,
        dry_run: bool,
        result: ScanAgingResult,
    ) -> None:
        for record in records:
            self._one(record, orders, now, now_text, dry_run, result)

    def _pause(self) -> None:
        if self._sleep is not None:
            self._sleep()

    def _sync_wall_draft(self, record: PublishRecord) -> None:
        if self._wall_drafts is None:
            return
        patch = getattr(self._wall_drafts, "patch_item", None)
        if not callable(patch):
            return
        price_fen = record.current_price_fen or record.price_fen
        updates: dict[str, Any] = {
            "status": record.status.value,
            "goofish_product_id": record.goofish_product_id or None,
        }
        if price_fen > 0:
            updates["xianyu_price_yuan"] = price_fen / 100
        if record.listed_at:
            updates["listed_at"] = record.listed_at
        if record.down_shelved_at:
            updates["down_shelved_at"] = record.down_shelved_at
        if record.price_tier > 0:
            updates["price_tier"] = record.price_tier
        patch(record.external_id, updates)

    def _save(self, record: PublishRecord, now_text: str, *, dry_run: bool) -> None:
        if dry_run:
            return
        record.updated_at = now_text
        self._state.upsert(record)
        self._sync_wall_draft(record)

    def _one(
        self,
        record: PublishRecord,
        orders: list[NormalizedOrder],
        now: datetime,
        now_text: str,
        dry_run: bool,
        result: ScanAgingResult,
    ) -> None:
        if not (record.goofish_product_id or "").strip():
            result.skipped.append(
                {"external_id": record.external_id, "reason": "missing goofish_product_id"}
            )
            return

        detail = self._detail(record)
        if detail is None:
            record.error = "product detail fetch failed; skipped aging action"
            result.skipped.append(
                {"external_id": record.external_id, "reason": "detail_fetch_failed"}
            )
            self._save(record, now_text, dry_run=dry_run)
            return

        self._apply_detail(record, detail)
        sale = _first_int(detail, ("sale_status", "saleStatus"))
        if sale in {_SALE_PENDING, _SALE_OFF}:
            result.skipped.append(
                {"external_id": record.external_id, "reason": "not_on_shelf"}
            )
            self._save(record, now_text, dry_run=dry_run)
            return

        if not (record.listed_at or "").strip():
            result.skipped.append(
                {"external_id": record.external_id, "reason": "missing listed_at"}
            )
            self._save(record, now_text, dry_run=dry_run)
            return

        listed = parse_shanghai(record.listed_at)
        if listed is None:
            result.skipped.append(
                {"external_id": record.external_id, "reason": "missing listed_at"}
            )
            self._save(record, now_text, dry_run=dry_run)
            return

        related = related_orders(
            orders,
            goofish_product_id=record.goofish_product_id,
            xianyu_item_id=record.xianyu_item_id,
            external_id=record.external_id,
        )
        decision = decide_freeze(related)
        record.last_order_check_at = now_text
        if decision.inconclusive:
            record.error = "order linkage inconclusive; skipped repricing"
            result.skipped.append(
                {"external_id": record.external_id, "reason": "order_linkage_inconclusive"}
            )
            self._save(record, now_text, dry_run=dry_run)
            return

        if decision.freeze:
            record.repricing_frozen = True
            record.frozen_reason = decision.reason
            if decision.sold:
                record.status = PublishStatus.SOLD
            record.error = ""
            result.frozen.append(
                {"external_id": record.external_id, "reason": decision.reason}
            )
            self._save(record, now_text, dry_run=dry_run)
            return

        if record.repricing_frozen or record.status == PublishStatus.SOLD:
            record.repricing_frozen = False
            record.frozen_reason = ""
            if record.status == PublishStatus.SOLD:
                record.status = PublishStatus.LISTED

        elapsed = elapsed_hours(listed, now)
        if should_down_shelf(elapsed, self._policy.down_shelf_hours):
            self._down_shelf(record, now_text, dry_run, result)
            return

        self._reprice(record, elapsed, now_text, dry_run, result, detail)

    def _detail(self, record: PublishRecord) -> dict[str, Any] | None:
        try:
            raw = self._goofish.get_product_detail(record.goofish_product_id)
        except Exception:
            return None
        ok, _msg = _api_ok(raw)
        if not ok:
            return None
        return _data_dict(raw)

    def _apply_detail(self, record: PublishRecord, detail: dict[str, Any]) -> None:
        item_id = _first_str(
            detail, ("item_id", "xy_item_id", "xianyu_item_id", "idle_item_id")
        )
        if item_id:
            record.xianyu_item_id = item_id
        if record.listed_at:
            return
        online = _first_int(detail, ("online_time", "publish_time", "up_time", "listed_at"))
        if online is None:
            return
        if online > 10_000_000_000:  # milliseconds
            online = online // 1000
        try:
            moment = datetime.fromtimestamp(online, tz=ensure_shanghai(datetime.now()).tzinfo)
        except (OverflowError, OSError, ValueError):
            return
        record.listed_at = format_shanghai(moment)

    def _down_shelf(
        self,
        record: PublishRecord,
        now_text: str,
        dry_run: bool,
        result: ScanAgingResult,
    ) -> None:
        if dry_run:
            result.down_shelved.append(
                {
                    "external_id": record.external_id,
                    "action": "would_down_shelf",
                    "price_tier": record.price_tier,
                }
            )
            return
        self._pause()
        try:
            raw = self._goofish.down_shelf_product(record.goofish_product_id)
            ok, msg = _api_ok(raw)
        except Exception as exc:  # noqa: BLE001
            ok, msg = False, str(exc)
        if ok:
            record.status = PublishStatus.DOWN_SHELVED
            record.down_shelved_at = now_text
            record.error = ""
            result.down_shelved.append(
                {"external_id": record.external_id, "price_tier": record.price_tier}
            )
        else:
            record.error = f"down shelf failed: {msg}"
            result.failed.append({"external_id": record.external_id, "error": record.error})
        self._save(record, now_text, dry_run=False)

    def _reprice(
        self,
        record: PublishRecord,
        elapsed: float,
        now_text: str,
        dry_run: bool,
        result: ScanAgingResult,
        detail: dict[str, Any] | None,
    ) -> None:
        tier = due_tier(elapsed, self._policy.interval_hours)
        if tier <= record.price_tier:
            self._save(record, now_text, dry_run=dry_run)
            return
        floor = resolve_floor_fen(
            hammer_fen=record.hammer_fen,
            cost_fen=record.cost_fen,
            extra_fen=self._policy.cost_floor_extra_fen,
        )
        current = record.current_price_fen or record.price_fen
        target = price_after_steps(
            current,
            tier - record.price_tier,
            discount=self._policy.discount,
            floor_fen=floor,
        )
        if target == current:
            record.price_tier = tier
            record.error = ""
            self._save(record, now_text, dry_run=dry_run)
            return
        if dry_run:
            result.repriced.append(
                {
                    "external_id": record.external_id,
                    "action": "would_reprice",
                    "from_fen": current,
                    "to_fen": target,
                    "price_tier": tier,
                }
            )
            return
        remote = _first_int(detail or {}, ("price", "current_price", "price_fen"))
        if remote is not None and remote == target:
            record.current_price_fen = target
            record.price_fen = target
            record.price_tier = tier
            record.last_repriced_at = now_text
            record.error = ""
            result.repriced.append(
                {
                    "external_id": record.external_id,
                    "from_fen": current,
                    "to_fen": target,
                    "price_tier": tier,
                    "note": "remote price already matched; state repaired",
                }
            )
            self._save(record, now_text, dry_run=False)
            return
        stock = _first_int(detail or {}, ("stock",))
        self._pause()
        try:
            raw = self._goofish.edit_product_price(
                record.goofish_product_id, price=target, stock=stock
            )
            ok, msg = _api_ok(raw)
        except Exception as exc:  # noqa: BLE001
            ok, msg = False, str(exc)
        if ok:
            record.current_price_fen = target
            record.price_fen = target
            record.price_tier = tier
            record.last_repriced_at = now_text
            record.error = ""
            result.repriced.append(
                {
                    "external_id": record.external_id,
                    "from_fen": current,
                    "to_fen": target,
                    "price_tier": tier,
                }
            )
        else:
            record.error = f"reprice failed: {msg}"
            result.failed.append({"external_id": record.external_id, "error": record.error})
        self._save(record, now_text, dry_run=False)
