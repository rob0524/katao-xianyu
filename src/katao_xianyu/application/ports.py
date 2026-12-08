from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol

from katao_xianyu.domain.models import PublishRecord, WonCard


class WinSource(Protocol):
    def list_wins(self) -> list[WonCard]:
        """Return real auction wins enriched with image/identity when available."""

    def get_win(self, external_id: str) -> WonCard | None:
        ...


class ListingStateStore(Protocol):
    def get(self, external_id: str) -> PublishRecord | None:
        ...

    def upsert(self, record: PublishRecord) -> None:
        ...

    def list_records(self) -> list[PublishRecord]:
        ...

    def is_listed(self, external_id: str) -> bool:
        ...

    def has_product(self, external_id: str) -> bool:
        """True when a record exists and already has a Goofish product id."""


class GoofishPort(Protocol):
    def get_authorize_list(self) -> Any:
        ...

    def list_categories(self, *, item_biz_type: int = 2, sp_biz_type: int | None = None) -> Any:
        ...

    def create_product(self, product_data: dict[str, Any]) -> Any:
        ...

    def publish_product(
        self,
        *,
        product_id: str | int,
        user_names: list[str],
        specify_publish_time: str | None = None,
        notify_url: str | None = None,
    ) -> Any:
        """Shelf product to Xianyu (async on Goofish side)."""

    def edit_product(self, product_data: dict[str, Any]) -> Any:
        """Full product edit. Prefer edit_product_price for price-only changes."""

    def edit_product_price(
        self,
        product_id: str | int,
        *,
        price: int,
        stock: int | None = None,
    ) -> Any:
        """Change price in fen via product_edit_stock. Does not rewrite title or images."""

    def down_shelf_product(self, product_id: str | int) -> Any:
        ...

    def get_product_detail(self, product_id: str | int) -> Any:
        ...

    def get_product_list(self, **kwargs: Any) -> Any:
        ...

    def get_order_list(self, **kwargs: Any) -> Any:
        ...


class CardCropper(Protocol):
    def crop_to_file(self, *, source_url: str, external_id: str) -> Path:
        """Download source image, crop card face, write JPEG cache. Raise on failure."""


class ImageHost(Protocol):
    def is_configured(self) -> bool:
        ...

    def upload(self, *, object_key: str, file_path: Path, content_type: str = "image/jpeg") -> str:
        """Upload file and return a public HTTPS URL."""
