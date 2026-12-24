from __future__ import annotations

import json
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from katao_xianyu.infrastructure._file_lock import ReentrantFileLock, atomic_write_json


def _now_iso() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def batch_from_source_task(source_task: str) -> str:
    """Extract BAJIAO57 from names like 2026-11-27-BAJIAO57-LIVE."""
    parts = [p for p in str(source_task).split("-") if p]
    for part in parts:
        upper = part.upper()
        if upper.startswith("BAJIAO") or upper.startswith("BATCH"):
            return upper
    # Fall back to task stem without -LIVE
    stem = str(source_task)
    if stem.upper().endswith("-LIVE"):
        stem = stem[: -len("-LIVE")]
    return stem


class JsonListingDraftsStore:
    """Wall-facing writeback file: state/listing-drafts.json (not listing-state.json)."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = ReentrantFileLock(path)

    @contextmanager
    def exclusive(self) -> Iterator[None]:
        with self._lock.acquire():
            yield

    def _read(self) -> dict[str, Any]:
        if not self._path.is_file():
            return {"version": 1, "updated_at": "", "drafts": []}
        with self._path.open(encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return {"version": 1, "updated_at": "", "drafts": []}
        drafts = data.get("drafts")
        if not isinstance(drafts, list):
            drafts = []
        return {
            "version": int(data.get("version") or 1),
            "updated_at": str(data.get("updated_at") or ""),
            "drafts": [d for d in drafts if isinstance(d, dict)],
        }

    def _write(self, payload: dict[str, Any]) -> None:
        atomic_write_json(self._path, payload, trailing_newline=True)

    def list_drafts(self) -> list[dict[str, Any]]:
        return list(self._read()["drafts"])

    def upsert(self, draft: dict[str, Any]) -> dict[str, Any]:
        item_id = str(draft.get("item_id") or "").strip()
        if not item_id:
            raise ValueError("listing draft missing item_id")
        with self.exclusive():
            payload = self._read()
            drafts = [d for d in payload["drafts"] if str(d.get("item_id")) != item_id]
            drafts.append(draft)
            drafts.sort(key=lambda d: (str(d.get("batch") or ""), str(d.get("item_id") or "")))
            payload = {
                "version": 1,
                "updated_at": _now_iso(),
                "drafts": drafts,
            }
            self._write(payload)
            return payload

    def patch_item(self, item_id: str, updates: dict[str, Any]) -> dict[str, Any] | None:
        """Update specific fields of an existing wall draft row in place."""
        target = str(item_id or "").strip()
        if not target:
            return None
        with self.exclusive():
            payload = self._read()
            updated_row: dict[str, Any] | None = None
            drafts: list[dict[str, Any]] = []
            for row in payload["drafts"]:
                if str(row.get("item_id")) == target:
                    merged = dict(row)
                    merged.update(updates)
                    updated_row = merged
                    drafts.append(merged)
                else:
                    drafts.append(row)
            if updated_row is None:
                return None
            drafts.sort(key=lambda d: (str(d.get("batch") or ""), str(d.get("item_id") or "")))
            self._write(
                {
                    "version": 1,
                    "updated_at": _now_iso(),
                    "drafts": drafts,
                }
            )
            return updated_row

    def replace_all(self, drafts: list[dict[str, Any]]) -> dict[str, Any]:
        cleaned = [d for d in drafts if isinstance(d, dict) and d.get("item_id")]
        cleaned.sort(key=lambda d: (str(d.get("batch") or ""), str(d.get("item_id") or "")))
        with self.exclusive():
            payload = {
                "version": 1,
                "updated_at": _now_iso(),
                "drafts": cleaned,
            }
            self._write(payload)
            return payload
