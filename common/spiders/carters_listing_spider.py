from __future__ import annotations

"""Carter's listing spider using the product state embedded in the HTML."""

import json
import re
from decimal import Decimal, InvalidOperation
from typing import Any

import scrapy

from common.spiders.base_listing_spider import BaseListingSpider
from common.spiders.carters_categories import CARTERS_CATEGORIES


_CHALLENGE_MARKERS = ("access denied", "verify you are human", "request unsuccessful")


def extract_listing_state(html: str) -> dict[str, Any]:
    """Parse the serialized product state object; never fall back to page markup."""
    if any(marker in html.lower() for marker in _CHALLENGE_MARKERS):
        raise ValueError("Carter's returned a challenge page")
    marker = re.search(r'"resultId"\s*:', html)
    if not marker:
        raise ValueError("Carter's HTML has no hydrated resultId")
    # The hydrated query serializes the product array immediately before resultId.
    array_end = html.rfind("]", 0, marker.start())
    array_start = html.rfind("[", 0, array_end)
    if array_start < 0 or array_end < 0:
        raise ValueError("Carter's result state did not contain a product array")
    try:
        products = json.loads(html[array_start:array_end + 1])
    except json.JSONDecodeError as exc:
        raise ValueError("Carter's hydrated product array is invalid JSON") from exc
    if not isinstance(products, list):
        raise ValueError("Carter's hydrated products are not an array")
    # Preserve relevant neighboring state without relying on unrelated page markup.
    tail = html[marker.start():]
    ids_match = re.search(r'"productIds"\s*:\s*(\[[^\]]*\])', tail)
    product_ids = json.loads(ids_match.group(1)) if ids_match else []
    return {"products": products, "productIds": product_ids}


class CartersListingSpider(BaseListingSpider):
    name = "carters_listing"
    allowed_domains = ["carters.com", "www.carters.com", "localhost", "127.0.0.1"]
    categories = CARTERS_CATEGORIES

    custom_settings = {
        "HTTPERROR_ALLOW_ALL": True,
        "FEED_EXPORT_FIELDS": [
            "category", "department", "item_id", "title", "url", "image_url",
            "price", "currency", "page", "position", "total_count", "source_url",
            "source", "raw", "timestamp",
        ],
    }

    async def start(self):
        selected = self.category_entry(self.category) if self.category else None
        target = self.resolve_target_url()
        yield scrapy.Request(
            target, callback=self.parse, errback=self._request_failed,
            headers={"User-Agent": "Mozilla/5.0 (compatible; common-scrapy/1.0)"},
            meta={"category": self.category or "custom",
                  "department": selected.get("group") if selected else None},
        )

    def parse(self, response: scrapy.http.Response):
        if response.status != 200:
            raise RuntimeError(f"Carter's listing returned HTTP {response.status}: {response.url}")
        try:
            state = extract_listing_state(response.text)
        except ValueError as exc:
            raise RuntimeError(f"Could not parse Carter's listing at {response.url}: {exc}") from exc

        products = state["products"]
        product_ids = state.get("productIds") or []
        total_count = self._integer(state.get("totalCount") or state.get("totalResults"))
        for position, product in enumerate(products, 1):
            if not isinstance(product, dict):
                continue
            item_id = (product.get("id") or product.get("productId") or product.get("sku")
                       or (product_ids[position - 1] if position <= len(product_ids) else None))
            url = product.get("url") or product.get("productUrl")
            yield {
                "category": response.meta["category"],
                "department": response.meta.get("department"),
                "item_id": str(item_id) if item_id is not None else None,
                "title": product.get("name") or product.get("title"),
                "url": response.urljoin(url) if url else None,
                "image_url": response.urljoin(product["img"]) if product.get("img") else None,
                "price": self._money(product.get("price")),
                "currency": "USD" if product.get("price") is not None else None,
                "page": 1,
                "position": position,
                "total_count": total_count,
                "source_url": response.url,
                "source": "carters_embedded_state",
                "raw": product,
            }

    @staticmethod
    def _money(value):
        if isinstance(value, dict):
            value = value.get("value") or value.get("amount")
        if value is None:
            return None
        try:
            return float(Decimal(str(value).replace("$", "").replace(",", "").strip()))
        except (InvalidOperation, ValueError):
            return None

    @staticmethod
    def _integer(value):
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _request_failed(failure):
        raise RuntimeError(f"Carter's listing request failed: {failure.value}")
