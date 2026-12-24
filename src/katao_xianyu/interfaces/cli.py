from __future__ import annotations

import argparse
import contextlib
import io
import json
import sys
from typing import Any

from katao_xianyu.application.backfill_listing import (
    BACKFILL_BATCH,
    BACKFILL_SOURCE,
    BackfillListing,
    apply_player_hint,
)
from katao_xianyu.application.build_draft import BuildDraft
from katao_xianyu.application.list_wins import ListPendingWins
from katao_xianyu.application.prepare_listing_image import (
    ImagePrepareError,
    PrepareListingImage,
)
from katao_xianyu.application.probe_shop import ProbeShop
from katao_xianyu.application.publish_listing import PublishListing
from katao_xianyu.application.write_wall_draft import WallDraftWriter
from katao_xianyu.domain.aging import format_shanghai
from katao_xianyu.domain.auction_title_parse import parse_identity_from_auction_title
from katao_xianyu.domain.listing_copy import goofish_len
from katao_xianyu.domain.models import PublishStatus, WonCard
from katao_xianyu.domain.title import build_title
from katao_xianyu.infrastructure.card_cropper import OpenCvCardCropper
from katao_xianyu.infrastructure.cardhobby_item_page import CardHobbyItemPageClient
from katao_xianyu.infrastructure.json_listing_drafts import JsonListingDraftsStore
from katao_xianyu.infrastructure.json_listing_state import JsonListingStateStore
from katao_xianyu.infrastructure.live_json_source import LiveJsonWinSource
from katao_xianyu.infrastructure.oss_image_host import build_image_host
from katao_xianyu.infrastructure.settings import Settings, load_settings


def _print_json(data: Any) -> None:
    print(json.dumps(data, ensure_ascii=False, indent=2, default=str))


def _now_iso() -> str:
    return format_shanghai()


def _compose(
    settings: Settings, *, resolve_missing_images: bool = True
) -> tuple[LiveJsonWinSource, JsonListingStateStore, CardHobbyItemPageClient]:
    item_page = CardHobbyItemPageClient()
    wins = LiveJsonWinSource(
        settings.results_dir,
        settings.runs_dir,
        item_page=item_page,
        resolve_missing_images=resolve_missing_images,
    )
    state = JsonListingStateStore(settings.listing_state_path)
    return wins, state, item_page


def _wall_writer(settings: Settings) -> WallDraftWriter:
    return WallDraftWriter(JsonListingDraftsStore(settings.listing_drafts_path))


def _compose_image_prep(
    settings: Settings,
    *,
    force_crop: bool = False,
    allow_watermark_heavy: bool = False,
    wins: LiveJsonWinSource | None = None,
    item_page: CardHobbyItemPageClient | None = None,
) -> tuple[LiveJsonWinSource, PrepareListingImage, CardHobbyItemPageClient]:
    if wins is None or item_page is None:
        wins, _state, item_page = _compose(settings)
    cropper = OpenCvCardCropper(
        settings.crops_dir,
        force=force_crop,
        allow_watermark_heavy=allow_watermark_heavy,
    )
    host = build_image_host(settings.image_oss)
    preparer = PrepareListingImage(
        wins,
        cropper,
        host,
        key_prefix=settings.image_oss_key_prefix,
        item_images=item_page,
    )
    return wins, preparer, item_page


def _card_from_wall_row(item_id: str, row: dict[str, Any]) -> WonCard:
    description = str(row.get("auction_title") or row.get("title") or "").strip()
    identity = apply_player_hint(
        parse_identity_from_auction_title(description),
        str(row.get("player") or ""),
    )
    return WonCard(
        external_id=item_id,
        source_task=str(row.get("batch") or BACKFILL_BATCH),
        auction_title=description,
        cost_yuan=float(row.get("deal_price_yuan") or 0.0),
        image_url="",
        identity=identity,
    )


def _require_goofish(settings: Settings):
    if not settings.goofish_ready:
        raise SystemExit(
            "Missing GOOFISH_APP_KEY / GOOFISH_APP_SECRET. Copy .env.example → .env"
        )
    from katao_xianyu.infrastructure.goofish_gateway import GoofishGateway

    # Never enable SDK debug on wall-facing publish path: debug prints can leak tokens.
    return GoofishGateway(
        settings.goofish_app_key,
        settings.goofish_app_secret,
        debug=False,
    )


def _write_wall_after_draft(
    settings: Settings,
    wins: LiveJsonWinSource,
    *,
    external_id: str,
    draft,
    card: WonCard | None = None,
    image_url: str = "",
    crop_path: str = "",
    goofish_product_id: str | None = None,
    listed_at: str | None = None,
    error: str | None = None,
    publish_status: str | None = None,
) -> dict[str, Any]:
    resolved_card = card if card is not None else wins.get_win(external_id)
    if resolved_card is None:
        raise KeyError(f"win not found: {external_id}")
    writer = _wall_writer(settings)
    existing = writer.get_existing(external_id)
    row = writer.from_parts(
        resolved_card,
        draft,
        image_url=image_url,
        crop_path=crop_path,
        goofish_product_id=goofish_product_id,
        listed_at=listed_at,
        error=error,
        publish_status=publish_status,
        existing=existing,
    )
    if existing and str(existing.get("source") or "") == BACKFILL_SOURCE:
        row["source"] = BACKFILL_SOURCE
        if existing.get("auction_title"):
            row["auction_title"] = existing["auction_title"]
        if existing.get("player"):
            row["player"] = existing["player"]
    writer.upsert_row(row)
    return row


def cmd_probe(args: argparse.Namespace, settings: Settings) -> int:
    gateway = _require_goofish(settings)
    # Swallow SDK stdout noise; only emit structured JSON.
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        result = ProbeShop(gateway).execute(
            list_categories=args.categories,
            sp_biz_type=args.sp_biz_type or (settings.shop.sp_biz_type or None),
        )
    _print_json(
        {
            "authorize_list": result.authorize_list,
            "categories": result.categories,
        }
    )
    return 0


def cmd_list_wins(args: argparse.Namespace, settings: Settings) -> int:
    wins, state, _item_page = _compose(settings)
    rows = ListPendingWins(wins, state).execute(include_listed=args.include_listed)
    payload = []
    for row in rows:
        card = row.card
        payload.append(
            {
                "external_id": card.external_id,
                "source_task": card.source_task,
                "cost_yuan": card.cost_yuan,
                "source_image_url": card.source_image_url,
                "auction_title": card.auction_title,
                "already_listed": row.already_listed,
                "status": row.status.value if row.status else None,
                "identity": {
                    "year": card.identity.year_raw or card.identity.year,
                    "brand": card.identity.brand,
                    "series": card.identity.series_display or card.identity.series,
                    "player": card.identity.player_query or list(card.identity.players),
                },
            }
        )
    _print_json({"count": len(payload), "wins": payload})
    return 0


def cmd_draft(args: argparse.Namespace, settings: Settings) -> int:
    wins, _state, _item_page = _compose(settings)
    card = wins.get_win(args.id)
    if card is None:
        raise KeyError(f"win not found: {args.id}")
    draft = BuildDraft(wins, settings.pricing).from_card(card)
    wall_row = _write_wall_after_draft(
        settings, wins, external_id=args.id, draft=draft, card=card
    )
    _print_json(
        {
            "external_id": draft.external_id,
            "source_task": draft.source_task,
            "auction_title_ref_only": draft.auction_title,
            "title": draft.title,
            "content": draft.content,
            "source_image_url": draft.source_image_url,
            "image_urls": list(draft.image_urls),
            "note": "image_urls empty until prepare-image / publish crops card face",
            "cost_fen": draft.cost_fen,
            "price_fen": draft.price_fen,
            "price_yuan": draft.price_fen / 100,
            "stuff_status": draft.stuff_status,
            "outer_id": draft.outer_id,
            "wall_draft": wall_row,
            "listing_drafts_path": str(settings.listing_drafts_path),
        }
    )
    return 0


def cmd_prepare_image(args: argparse.Namespace, settings: Settings) -> int:
    # --force: re-crop cache + accept watermark-heavy crops after human review
    # (same semantics as backfill --force). Without --upload, OSS is untouched.
    wins, preparer, _item_page = _compose_image_prep(
        settings,
        force_crop=args.force,
        allow_watermark_heavy=bool(args.force),
    )
    require_public = bool(args.upload)
    if args.upload and not settings.image_host_ready:
        raise SystemExit(
            "IMAGE_OSS_* not configured; prepare-image without --upload still works locally"
        )
    card = wins.get_win(args.id)
    if card is None:
        raise KeyError(f"win not found: {args.id}")
    prepared = preparer.execute(
        args.id,
        require_public_url=require_public,
        source_url=card.source_image_url.strip() or None,
    )
    draft = BuildDraft(wins, settings.pricing).from_card(card)
    wall_row = _write_wall_after_draft(
        settings,
        wins,
        external_id=args.id,
        draft=draft,
        card=card,
        image_url=prepared.public_url or "",
        crop_path=str(prepared.local_path),
    )
    _print_json(
        {
            "external_id": prepared.external_id,
            "source_url": prepared.source_url,
            "local_path": str(prepared.local_path),
            "public_url": prepared.public_url,
            "uploaded": bool(prepared.public_url),
            "wall_draft": wall_row,
            "listing_drafts_path": str(settings.listing_drafts_path),
            "note": (
                "Open local_path to verify crop (seller watermark around edges should be gone). "
                "Center-of-card watermarks are not removed. "
                "Abnormal aspect crops are refused for manual review."
            ),
        }
    )
    return 0


def cmd_sync_wall_drafts(args: argparse.Namespace, settings: Settings) -> int:
    """Rebuild state/listing-drafts.json for all current wins (read-only feed writeback)."""
    wins, state, _item_page = _compose(settings)
    builder = BuildDraft(wins, settings.pricing)
    writer = _wall_writer(settings)
    existing_by_id = {
        str(row.get("item_id")): row for row in writer.store.list_drafts()
    }
    rows: list[dict[str, Any]] = []
    win_ids: set[str] = set()
    for card in wins.list_wins():
        win_ids.add(card.external_id)
        draft = builder.from_card(card)
        existing = existing_by_id.get(card.external_id)
        crop_path = ""
        image_url = ""
        if existing:
            crop_path = str(existing.get("crop_path") or "")
            image_url = str(existing.get("image_url") or "")
        local_crop = settings.crops_dir / f"{card.external_id}.jpg"
        if local_crop.is_file() and not crop_path:
            crop_path = str(local_crop)
        listed_record = state.get(card.external_id)
        product_id = None
        listed_at = None
        pub_status = None
        if listed_record:
            if listed_record.current_price_fen > 0:
                draft = draft.with_overrides(price_fen=listed_record.current_price_fen)
            if listed_record.goofish_product_id:
                product_id = listed_record.goofish_product_id
            if listed_record.status in {
                PublishStatus.LISTED,
                PublishStatus.CONFIRMED,
                PublishStatus.SOLD,
                PublishStatus.DOWN_SHELVED,
            }:
                pub_status = listed_record.status.value
            if listed_record.listed_at:
                listed_at = listed_record.listed_at
            elif listed_record.status == PublishStatus.LISTED:
                listed_at = listed_record.updated_at or _now_iso()
        row = writer.from_parts(
            card,
            draft,
            image_url=image_url,
            crop_path=crop_path,
            goofish_product_id=product_id,
            listed_at=listed_at,
            publish_status=pub_status,
            existing=existing,
        )
        rows.append(row)
    # Keep backfilled rows that are not in current live wins (§8).
    preserved = 0
    for item_id, existing in existing_by_id.items():
        if item_id in win_ids:
            continue
        if str(existing.get("source") or "") != BACKFILL_SOURCE:
            continue
        merged = dict(existing)
        listed_record = state.get(item_id)
        if listed_record:
            if listed_record.goofish_product_id:
                merged["goofish_product_id"] = listed_record.goofish_product_id
            if listed_record.current_price_fen > 0:
                merged["xianyu_price_yuan"] = listed_record.current_price_fen / 100
            if listed_record.listed_at:
                merged["listed_at"] = listed_record.listed_at
            if listed_record.status in {
                PublishStatus.LISTED,
                PublishStatus.CONFIRMED,
                PublishStatus.SOLD,
                PublishStatus.DOWN_SHELVED,
            }:
                merged["status"] = listed_record.status.value
        rows.append(merged)
        preserved += 1
    payload = writer.store.replace_all(rows)
    _print_json(
        {
            "ok": True,
            "count": len(rows),
            "preserved_backfill": preserved,
            "listing_drafts_path": str(settings.listing_drafts_path),
            "updated_at": payload.get("updated_at"),
            "drafts": rows,
        }
    )
    return 0


def cmd_backfill(args: argparse.Namespace, settings: Settings) -> int:
    """补录老卡：卡淘主图裁切 → 文案模板 → 写入 listing-drafts（不动已有 13 条）。"""
    if args.upload and not settings.image_host_ready:
        raise SystemExit("IMAGE_OSS_* not configured; cannot upload cropped image")
    item_page = CardHobbyItemPageClient()
    # Dummy win source: prepare uses explicit source_url from item page.
    wins = LiveJsonWinSource(
        settings.results_dir,
        settings.runs_dir,
        item_page=item_page,
        resolve_missing_images=False,
    )
    # --force: re-crop cache + accept watermark-heavy crops after human review
    # (e.g. Dalot 153189819 where mat sits below a clean card face).
    cropper = OpenCvCardCropper(
        settings.crops_dir,
        force=args.force,
        allow_watermark_heavy=bool(args.force),
    )
    host = build_image_host(settings.image_oss)
    preparer = PrepareListingImage(
        wins,
        cropper,
        host,
        key_prefix=settings.image_oss_key_prefix,
        item_images=item_page,
    )
    backfill = BackfillListing(
        preparer=preparer,
        writer=_wall_writer(settings),
        pricing=settings.pricing,
        item_images=item_page,
        require_upload=bool(args.upload),
    )
    result = backfill.execute(
        item_id=args.id,
        player=args.player,
        description=args.description,
        cost_yuan=args.cost_yuan,
    )
    result["listing_drafts_path"] = str(settings.listing_drafts_path)
    _print_json(result)
    return 0


def cmd_scan_aging(args: argparse.Namespace, settings: Settings) -> int:
    """Discount unsold listings every 48h and down-shelf them after 7 days."""
    import time
    from datetime import datetime

    from katao_xianyu.application.scan_aging import ScanAging
    from katao_xianyu.domain.aging import SHANGHAI, parse_shanghai

    if args.now:
        moment = parse_shanghai(args.now)
        if moment is None:
            raise SystemExit(f"invalid --now: {args.now}")
    else:
        moment = datetime.now(SHANGHAI)
    state = JsonListingStateStore(settings.listing_state_path)
    wall_store = JsonListingDraftsStore(settings.listing_drafts_path)
    gateway = _require_goofish(settings)
    dry_run = bool(args.dry_run)
    scanner = ScanAging(
        gateway,
        state,
        settings.aging,
        sleep=None if dry_run else (lambda: time.sleep(0.2)),
        wall_drafts=wall_store,
    )
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        result = scanner.execute(
            now=moment,
            dry_run=dry_run,
            external_id=(args.id or "").strip() or None,
        )
    _print_json(result.to_dict())
    return 0 if result.ok else 1


def cmd_create_unpublished(args: argparse.Namespace, settings: Settings) -> int:
    """Create product using cropped public image URL only (never raw CardHobby)."""
    wins, state, item_page = _compose(settings)
    _wins, preparer, _page = _compose_image_prep(
        settings,
        force_crop=args.force_crop,
        allow_watermark_heavy=bool(args.force_crop),
        wins=wins,
        item_page=item_page,
    )
    card = wins.get_win(args.id)
    source_url: str | None = None
    backfill_row: dict[str, Any] | None = None
    if card is None:
        backfill_row = _wall_writer(settings).get_existing(args.id)
        if backfill_row is None:
            raise KeyError(f"win not found: {args.id}")
        card = _card_from_wall_row(args.id, backfill_row)
        try:
            source_url = (item_page.fetch_main_image_url(args.id) or "").strip() or None
        except Exception as exc:  # noqa: BLE001
            raise ImagePrepareError(
                f"no source image for {args.id}; item page fetch failed: {exc}"
            ) from exc
    else:
        source_url = card.source_image_url.strip() or None

    # Prepare first so missing OSS fails before Goofish SDK init (SDK prints keys).
    prepared = preparer.execute(args.id, require_public_url=True, source_url=source_url)
    if not prepared.public_url:
        raise ImagePrepareError(f"missing public URL after prepare for {args.id}")
    gateway = _require_goofish(settings)
    builder = BuildDraft(wins, settings.pricing)
    draft = builder.from_card(card)
    if backfill_row is not None:
        if backfill_row.get("title"):
            draft = draft.with_overrides(title=str(backfill_row["title"]))
        if backfill_row.get("content"):
            draft = draft.with_overrides(content=str(backfill_row["content"]))
        if backfill_row.get("xianyu_price_yuan"):
            draft = draft.with_overrides(
                price_fen=int(round(float(backfill_row["xianyu_price_yuan"]) * 100))
            )
    draft = draft.with_overrides(image_urls=(prepared.public_url,))

    # Wall / production must pass --title-prefix "" ; default keeps [测试] safety prefix.
    prefix = args.title_prefix if args.title_prefix is not None else "[测试]"
    if args.title:
        draft = draft.with_overrides(title=args.title)
    elif prefix and goofish_len(f"{prefix}{draft.title}") > 60:
        title_budget = max(1, 60 - goofish_len(prefix))
        draft = draft.with_overrides(
            title=build_title(card.identity, fallback=card.external_id, max_len=title_budget)
        )
    if getattr(args, "content", None):
        draft = draft.with_overrides(content=args.content)
    if args.price_yuan is not None:
        if args.price_yuan <= 0:
            raise ValueError("price_yuan must be > 0")
        draft = draft.with_overrides(price_fen=int(round(args.price_yuan * 100)))

    publish_now = not bool(getattr(args, "no_publish", False))
    publisher = PublishListing(gateway, state, settings.shop)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        result = publisher.execute(
            draft,
            title_prefix=prefix,
            force=args.force,
            publish_now=publish_now,
        )

    listed_at = (
        result.record.listed_at or _now_iso()
        if result.ok and result.record.status == PublishStatus.LISTED
        else None
    )
    wall_row = _write_wall_after_draft(
        settings,
        wins,
        external_id=args.id,
        draft=draft,
        card=card,
        image_url=prepared.public_url,
        crop_path=str(prepared.local_path),
        goofish_product_id=result.record.goofish_product_id or None,
        listed_at=listed_at,
        error=None if result.ok else (result.record.error or result.note or "publish failed"),
        publish_status=result.record.status.value if result.ok else None,
    )
    # Structured only — never echo SDK raw stdout / token-bearing debug blobs.
    _print_json(
        {
            "ok": result.ok,
            "external_id": result.record.external_id,
            "status": result.record.status.value,
            "goofish_product_id": result.record.goofish_product_id,
            "publish_now": publish_now,
            "error": result.record.error,
            "title": result.record.title,
            "price_fen": result.record.price_fen,
            "listing_image_url": prepared.public_url,
            "crop_local_path": str(prepared.local_path),
            "wall_draft": wall_row,
            "note": " ".join(
                part
                for part in (
                    result.note,
                    "create_product then product_publish (直接上架). "
                    "Use --no-publish to leave in 待发布. "
                    'For production listings pass --title-prefix "". '
                    "Goofish publish is async; App 可见性可能稍有延迟。",
                )
                if part
            ),
        }
    )
    return 0 if result.ok else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="katao-xianyu",
        description="CardHobby wins → Xianyu via Goofish (layered CLI)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    probe = sub.add_parser("probe", help="Check authorized shops (Phase 0)")
    probe.add_argument(
        "--categories",
        action="store_true",
        help="Also list product categories for ordinary goods",
    )
    probe.add_argument(
        "--sp-biz-type",
        type=int,
        default=None,
        help="Industry type filter when listing categories",
    )
    probe.set_defaults(func=cmd_probe)

    list_wins = sub.add_parser("list-wins", help="List real wins not yet listed")
    list_wins.add_argument(
        "--include-listed",
        action="store_true",
        help="Include already listed ids",
    )
    list_wins.set_defaults(func=cmd_list_wins)

    draft = sub.add_parser("draft", help="Build rewritten title/content draft for a win id")
    draft.add_argument("--id", required=True, help="CardHobby item id")
    draft.set_defaults(func=cmd_draft)

    prepare = sub.add_parser(
        "prepare-image",
        help="Crop CardHobby image to card face; optionally upload to OSS",
    )
    prepare.add_argument("--id", required=True, help="CardHobby item id")
    prepare.add_argument(
        "--force",
        action="store_true",
        help=(
            "Re-crop even if state/crops/{id}.jpg exists; also accept crops that "
            "fail the watermark-mat heuristic after human review of the source image"
        ),
    )
    prepare.add_argument(
        "--upload",
        action="store_true",
        help=(
            "Upload cropped JPEG to IMAGE_OSS_* and print public URL "
            "(without this flag, local crop only — OSS is not overwritten)"
        ),
    )
    prepare.set_defaults(func=cmd_prepare_image)

    sync = sub.add_parser(
        "sync-wall-drafts",
        help="Rebuild state/listing-drafts.json for muse wall feed",
    )
    sync.set_defaults(func=cmd_sync_wall_drafts)

    backfill = sub.add_parser(
        "backfill",
        help="Backfill a missing win into listing-drafts (jqimg crop + copy template)",
    )
    backfill.add_argument("--id", required=True, help="CardHobby item id")
    backfill.add_argument("--player", required=True, help="Player name from wall record")
    backfill.add_argument(
        "--description",
        required=True,
        help="Card-face description used as parse source (do not invent fields)",
    )
    backfill.add_argument(
        "--cost-yuan",
        type=float,
        required=True,
        help="Deal / hammer price in yuan",
    )
    backfill.add_argument(
        "--upload",
        action="store_true",
        help="Upload cropped JPEG to IMAGE_OSS_* (recommended for wall-ready)",
    )
    backfill.add_argument(
        "--force",
        action="store_true",
        help=(
            "Re-crop even if state/crops/{id}.jpg exists; also accept crops that "
            "fail the watermark-mat heuristic after human review of the source image"
        ),
    )
    backfill.set_defaults(func=cmd_backfill)

    create = sub.add_parser(
        "create-unpublished",
        help="Crop+upload, create product, then publish to Xianyu (default)",
    )
    create.add_argument("--id", required=True, help="CardHobby item id")
    create.add_argument("--title", default=None, help="Override generated title")
    create.add_argument(
        "--content",
        default=None,
        help="Override generated listing content (wall-finalized copy verbatim)",
    )
    create.add_argument(
        "--price-yuan",
        type=float,
        default=None,
        help="Override suggested price in yuan",
    )
    create.add_argument(
        "--title-prefix",
        default="[测试]",
        help='Prefix for safety; pass "" for production wall listings',
    )
    create.add_argument(
        "--no-publish",
        action="store_true",
        help="Only create in 闲管家待发布; skip product_publish",
    )
    create.add_argument(
        "--force",
        action="store_true",
        help="Create even if state says already listed",
    )
    create.add_argument(
        "--force-crop",
        action="store_true",
        help="Re-run card crop before upload",
    )
    create.set_defaults(func=cmd_create_unpublished)

    aging = sub.add_parser(
        "scan-aging",
        help="Discount unsold listings every 48h; down-shelf after 7 days",
    )
    aging.add_argument(
        "--dry-run",
        action="store_true",
        help="Print planned reprices and down-shelves; do not call write APIs or save state",
    )
    aging.add_argument("--id", default="", help="Only this CardHobby item id")
    aging.add_argument(
        "--now",
        default="",
        help="Override current time (ISO8601, Asia/Shanghai if no offset)",
    )
    aging.set_defaults(func=cmd_scan_aging)

    return parser


def main(argv: list[str] | None = None) -> None:
    parser = build_parser()
    args = parser.parse_args(argv)
    settings = load_settings()
    try:
        code = args.func(args, settings)
    except KeyError as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    except (ValueError, ImagePrepareError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
    raise SystemExit(code)


if __name__ == "__main__":
    main()
