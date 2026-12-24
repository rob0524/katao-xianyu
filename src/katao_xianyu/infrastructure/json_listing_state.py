from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from katao_xianyu.domain.models import PublishRecord, PublishStatus
from katao_xianyu.infrastructure._file_lock import ReentrantFileLock, atomic_write_json


class JsonListingStateStore:
    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = ReentrantFileLock(path)

    @contextmanager
    def exclusive(self) -> Iterator[None]:
        """Process-wide lock so scan-aging and publish cannot rewrite the file together."""
        with self._lock.acquire():
            yield

    def _read_all(self) -> dict[str, dict]:
        if not self._path.is_file():
            return {}
        with self._path.open(encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return {}
        records = data.get("records")
        if isinstance(records, dict):
            return records
        return {}

    def _write_all(self, records: dict[str, dict]) -> None:
        atomic_write_json(self._path, {"records": records})

    @staticmethod
    def _from_dict(external_id: str, data: dict) -> PublishRecord:
        status_raw = data.get("status", PublishStatus.PENDING.value)
        try:
            status = PublishStatus(status_raw)
        except ValueError:
            status = PublishStatus.PENDING
        return PublishRecord(
            external_id=external_id,
            status=status,
            source_task=str(data.get("source_task") or ""),
            goofish_product_id=str(data.get("goofish_product_id") or ""),
            xianyu_item_id=str(data.get("xianyu_item_id") or ""),
            title=str(data.get("title") or ""),
            price_fen=int(data.get("price_fen") or 0),
            error=str(data.get("error") or ""),
            updated_at=str(data.get("updated_at") or ""),
            listed_at=str(data.get("listed_at") or ""),
            hammer_fen=int(data.get("hammer_fen") or 0),
            initial_price_fen=int(data.get("initial_price_fen") or 0),
            current_price_fen=int(data.get("current_price_fen") or 0),
            cost_fen=int(data.get("cost_fen") or 0),
            price_tier=int(data.get("price_tier") or 0),
            last_repriced_at=str(data.get("last_repriced_at") or ""),
            repricing_frozen=bool(data.get("repricing_frozen") or False),
            frozen_reason=str(data.get("frozen_reason") or ""),
            last_order_check_at=str(data.get("last_order_check_at") or ""),
            down_shelved_at=str(data.get("down_shelved_at") or ""),
        )

    @staticmethod
    def _to_dict(record: PublishRecord) -> dict:
        return {
            "status": record.status.value,
            "source_task": record.source_task,
            "goofish_product_id": record.goofish_product_id,
            "xianyu_item_id": record.xianyu_item_id,
            "title": record.title,
            "price_fen": record.price_fen,
            "error": record.error,
            "updated_at": record.updated_at,
            "listed_at": record.listed_at,
            "hammer_fen": record.hammer_fen,
            "initial_price_fen": record.initial_price_fen,
            "current_price_fen": record.current_price_fen,
            "cost_fen": record.cost_fen,
            "price_tier": record.price_tier,
            "last_repriced_at": record.last_repriced_at,
            "repricing_frozen": record.repricing_frozen,
            "frozen_reason": record.frozen_reason,
            "last_order_check_at": record.last_order_check_at,
            "down_shelved_at": record.down_shelved_at,
        }

    def get(self, external_id: str) -> PublishRecord | None:
        raw = self._read_all().get(external_id)
        if raw is None:
            return None
        return self._from_dict(external_id, raw)

    def upsert(self, record: PublishRecord) -> None:
        with self.exclusive():
            all_records = self._read_all()
            all_records[record.external_id] = self._to_dict(record)
            self._write_all(all_records)

    def list_records(self) -> list[PublishRecord]:
        return [
            self._from_dict(eid, data) for eid, data in sorted(self._read_all().items())
        ]

    def is_listed(self, external_id: str) -> bool:
        record = self.get(external_id)
        return bool(record and record.status == PublishStatus.LISTED)

    def has_product(self, external_id: str) -> bool:
        record = self.get(external_id)
        return bool(record and (record.goofish_product_id or "").strip())
