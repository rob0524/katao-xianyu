from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from katao_xianyu.domain.auction_title_parse import (
    identity_is_empty,
    merge_identity,
    parse_identity_from_auction_title,
)
from katao_xianyu.domain.models import CardIdentity, WonCard
from katao_xianyu.infrastructure.cardhobby_item_page import (
    CardHobbyItemPageClient,
    CardHobbyItemPageError,
)


def _load_json(path: Path) -> Any:
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def _as_float(value: Any) -> float:
    if value is None or value == "":
        return 0.0
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _iter_won_items(summary: dict[str, Any]) -> list[dict[str, Any]]:
    wins = summary.get("wins")
    if isinstance(wins, list) and wins:
        return [w for w in wins if isinstance(w, dict)]
    items = summary.get("items") or []
    out: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        if item.get("outcome") == "won":
            out.append(item)
    return out


class LiveJsonWinSource:
    """Read LIVE settlement JSON and enrich identity/image without relying on list.json.

    Identity: prefer list.json when present; otherwise parse auction_title (live-summary
    already has the full title text). Image: prefer summary/list image; otherwise fetch
    jqimg from the public CardHobby item page (same path the wall image backfill uses).
    """

    def __init__(
        self,
        results_dir: Path,
        runs_dir: Path,
        *,
        item_page: CardHobbyItemPageClient | None = None,
        resolve_missing_images: bool = True,
    ) -> None:
        self._results_dir = results_dir
        self._runs_dir = runs_dir
        self._list_index: dict[str, dict[str, Any]] | None = None
        self._item_page = item_page if item_page is not None else CardHobbyItemPageClient()
        self._resolve_missing_images = resolve_missing_images

    def _build_list_index(self) -> dict[str, dict[str, Any]]:
        index: dict[str, dict[str, Any]] = {}
        if not self._runs_dir.is_dir():
            return index
        # Nested worktrees keep list.json deeper than runs/<task>/list.json
        for list_path in sorted(self._runs_dir.rglob("list.json")):
            try:
                data = _load_json(list_path)
            except (OSError, json.JSONDecodeError):
                continue
            items = data.get("items") if isinstance(data, dict) else None
            if not isinstance(items, list):
                continue
            for item in items:
                if not isinstance(item, dict):
                    continue
                item_id = str(item.get("id") or "")
                if not item_id:
                    continue
                # Prefer entries that already have image + identity
                prev = index.get(item_id)
                if prev is None:
                    index[item_id] = item
                    continue
                prev_score = int(bool(prev.get("image"))) + int(
                    isinstance(prev.get("identity"), dict)
                )
                new_score = int(bool(item.get("image"))) + int(
                    isinstance(item.get("identity"), dict)
                )
                if new_score >= prev_score:
                    index[item_id] = item
        return index

    def _enrichment(self, external_id: str) -> dict[str, Any]:
        if self._list_index is None:
            self._list_index = self._build_list_index()
        return self._list_index.get(external_id, {})

    def _resolve_identity(
        self, raw: dict[str, Any], enrich: dict[str, Any], auction_title: str
    ) -> CardIdentity:
        identity_data = enrich.get("identity") if isinstance(enrich.get("identity"), dict) else {}
        if not identity_data and isinstance(raw.get("identity"), dict):
            identity_data = raw["identity"]
        identity = CardIdentity.from_dict(identity_data)
        # katao-bid settlement often leaves identity empty; auction_title is still complete.
        parsed = parse_identity_from_auction_title(auction_title)
        if identity_is_empty(identity):
            return parsed
        return merge_identity(identity, parsed)

    def _resolve_image(self, external_id: str, raw: dict[str, Any], enrich: dict[str, Any]) -> str:
        image = str(
            raw.get("image")
            or raw.get("source_image_url")
            or enrich.get("image")
            or enrich.get("source_image_url")
            or ""
        ).strip()
        if image or not self._resolve_missing_images:
            return image
        try:
            return self._item_page.fetch_main_image_url(external_id)
        except CardHobbyItemPageError:
            return ""

    def _to_won_card(self, raw: dict[str, Any], source_task: str) -> WonCard | None:
        external_id = str(raw.get("id") or "").strip()
        if not external_id:
            return None
        # Prefer explicit won; wins[] entries may omit outcome
        outcome = raw.get("outcome")
        if outcome is not None and outcome != "won":
            return None

        enrich = self._enrichment(external_id)
        auction_title = str(raw.get("title") or enrich.get("title") or "").strip()
        identity = self._resolve_identity(raw, enrich, auction_title)
        image = self._resolve_image(external_id, raw, enrich)

        cost = _as_float(raw.get("final_price"))
        if cost <= 0:
            cost = _as_float(raw.get("ceiling"))

        return WonCard(
            external_id=external_id,
            source_task=source_task,
            auction_title=auction_title,
            cost_yuan=cost,
            image_url=image,
            identity=identity,
            auction_link=str(raw.get("link") or enrich.get("link") or ""),
            payment_due=str(raw.get("payment_due") or ""),
            final_price_raw=str(raw.get("final_price") or ""),
        )

    def _scan_raw_wins(self) -> dict[str, tuple[dict[str, Any], str]]:
        """Read local LIVE summaries without triggering remote item-page HTTP calls."""
        if not self._results_dir.is_dir():
            return {}
        by_id: dict[str, tuple[dict[str, Any], str]] = {}
        for summary_path in sorted(self._results_dir.rglob("live-summary.json")):
            parent_name = summary_path.parent.name
            if "LIVE" not in parent_name.upper():
                continue
            source_task = parent_name
            try:
                summary = _load_json(summary_path)
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(summary, dict):
                continue
            for raw in _iter_won_items(summary):
                external_id = str(raw.get("id") or "").strip()
                if not external_id:
                    continue
                outcome = raw.get("outcome")
                if outcome is not None and outcome != "won":
                    continue
                # Later files (sorted paths) overwrite duplicate ids
                by_id[external_id] = (raw, source_task)
        return by_id

    def list_wins(self) -> list[WonCard]:
        by_id: dict[str, WonCard] = {}
        for external_id, (raw, source_task) in self._scan_raw_wins().items():
            card = self._to_won_card(raw, source_task)
            if card is not None:
                by_id[external_id] = card
        return sorted(by_id.values(), key=lambda c: (c.source_task, c.external_id))

    def get_win(self, external_id: str) -> WonCard | None:
        target = str(external_id or "").strip()
        if not target:
            return None
        hit = self._scan_raw_wins().get(target)
        if hit is None:
            return None
        raw, source_task = hit
        return self._to_won_card(raw, source_task)
