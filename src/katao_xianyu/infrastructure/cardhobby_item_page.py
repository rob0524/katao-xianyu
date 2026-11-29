from __future__ import annotations

import re
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

# Wall image backfill already proved jqimg on the public item page is reliable.
# Prefer this over empty live-summary source_image_url / missing runs/*/list.json.
_ITEM_URL = "https://www.cardhobby.com.cn/market/item/{item_id}"
_JQIMG_RE = re.compile(
    r"""jqimg\s*=\s*["']([^"']+)["']""",
    flags=re.IGNORECASE,
)
_TITLE_RE = re.compile(r"<title>(.*?)</title>", flags=re.IGNORECASE | re.DOTALL)


class CardHobbyItemPageError(RuntimeError):
    """Failed to read or parse a CardHobby item page."""


class CardHobbyItemPageClient:
    """Read-only helper: fetch public item HTML and extract main image / title."""

    def __init__(self, *, timeout_sec: float = 20.0, user_agent: str = "katao-xianyu/0.1") -> None:
        self._timeout = timeout_sec
        self._user_agent = user_agent
        self._image_cache: dict[str, str] = {}
        self._title_cache: dict[str, str] = {}

    def item_url(self, item_id: str) -> str:
        return _ITEM_URL.format(item_id=str(item_id).strip())

    def _fetch_html(self, item_id: str) -> str:
        url = self.item_url(item_id)
        req = Request(url, headers={"User-Agent": self._user_agent, "Referer": url})
        try:
            with urlopen(req, timeout=self._timeout) as resp:  # noqa: S310 — fixed public host
                return resp.read().decode("utf-8", errors="replace")
        except (HTTPError, URLError, TimeoutError, OSError) as exc:
            raise CardHobbyItemPageError(f"fetch item page failed for {item_id}: {exc}") from exc

    def fetch_main_image_url(self, item_id: str) -> str:
        item_id = str(item_id).strip()
        if not item_id:
            return ""
        cached = self._image_cache.get(item_id)
        if cached is not None:
            return cached
        html = self._fetch_html(item_id)
        match = _JQIMG_RE.search(html)
        if not match:
            self._image_cache[item_id] = ""
            raise CardHobbyItemPageError(f"jqimg not found on item page {item_id}")
        url = match.group(1).strip()
        self._image_cache[item_id] = url
        title_match = _TITLE_RE.search(html)
        if title_match:
            self._title_cache[item_id] = " ".join(title_match.group(1).split())
        return url

    def fetch_page_title(self, item_id: str) -> str:
        item_id = str(item_id).strip()
        if item_id in self._title_cache:
            return self._title_cache[item_id]
        # Populates title cache via image fetch path when possible
        try:
            self.fetch_main_image_url(item_id)
        except CardHobbyItemPageError:
            html = self._fetch_html(item_id)
            title_match = _TITLE_RE.search(html)
            if title_match:
                self._title_cache[item_id] = " ".join(title_match.group(1).split())
        return self._title_cache.get(item_id, "")
