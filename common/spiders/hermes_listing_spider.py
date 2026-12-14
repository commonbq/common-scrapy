from __future__ import annotations

import json
import re
from collections.abc import Iterator
from urllib.parse import urljoin

import scrapy

from common.spiders.base_listing_spider import BaseListingSpider
from common.spiders.hermes_categories import HERMES_CATEGORIES


class HermesListingSpider(BaseListingSpider):
    """Hermès product listings from Angular's serialized ``hermes-state`` bootstrap."""

    name = "hermes_listing"
    allowed_domains = ["hermes.com", "www.hermes.com"]
    categories = HERMES_CATEGORIES

    custom_settings = {
        "HTTPERROR_ALLOW_ALL": True,
        "DOWNLOAD_DELAY": 0.5,
        "FEED_EXPORT_FIELDS": [
            "category", "item_id", "title", "variant_title", "url", "price",
            "currency", "availability", "image_url", "page", "position",
            "source_url", "source", "timestamp",
        ],
    }

    async def start(self):
        self._seen_ids: set[str] = set()
        url = self.resolve_target_url()
        yield scrapy.Request(
            url,
            callback=self.parse,
            headers={"Accept": "text/html,application/xhtml+xml"},
            meta={"category": self.category or "custom", "page": 1},
        )

    def parse(self, response: scrapy.http.Response):
        if response.status != 200:
            raise RuntimeError(f"Hermès category returned HTTP {response.status}: {response.url}")

        state_text = response.xpath('//script[@id="hermes-state"]/text()').get()
        if not state_text:
            raise RuntimeError(f"Hermès serialized application bootstrap absent: {response.url}")
        try:
            state = json.loads(state_text)
        except (TypeError, ValueError) as exc:
            raise RuntimeError(f"Hermès application bootstrap is invalid JSON: {response.url}") from exc

        products = list(self._products_from_state(state))
        if not products:
            raise RuntimeError(f"Hermès application bootstrap contains no product records: {response.url}")

        for position, product in enumerate(products, start=1):
            item_id = self._first(product, "sku", "productCode", "code", "productId", "id")
            title = self._first(product, "name", "productName", "title", "label")
            if not item_id or not title or str(item_id) in self._seen_ids:
                continue
            self._seen_ids.add(str(item_id))

            price = self._price(product)
            image = self._image(product)
            href = self._first(product, "url", "productUrl", "href", "canonicalUrl")
            if isinstance(href, dict):
                href = href.get("url") or href.get("href")
            yield {
                "category": response.meta["category"],
                "item_id": str(item_id),
                "title": str(title).strip(),
                "variant_title": self._first(product, "variantTitle", "variantName", "avgColor", "color"),
                "url": urljoin(response.url, href) if href else None,
                "price": price,
                "currency": self._currency(product, price),
                "availability": self._availability(product),
                "image_url": urljoin(response.url, image) if image else None,
                "page": response.meta["page"],
                "position": position,
                "source_url": response.url,
                "source": "hermes_application_bootstrap",
                "timestamp": self.get_timestamp().isoformat(),
            }

    @classmethod
    def _products_from_state(cls, value, key: str = "") -> Iterator[dict]:
        """Yield product mappings found in serialized category/API bootstrap state."""
        if isinstance(value, str):
            stripped = value.strip()
            if stripped.startswith(("{", "[")):
                try:
                    yield from cls._products_from_state(json.loads(stripped), key)
                except (TypeError, ValueError):
                    pass
            return
        if isinstance(value, list):
            records = [row for row in value if isinstance(row, dict)]
            if records and key.lower() in {"products", "items", "productlist", "product_list"}:
                for record in records:
                    if cls._first(record, "productCode", "productId", "sku", "id") and cls._first(
                        record, "name", "productName", "title", "label"
                    ):
                        yield record
            for entry in value:
                yield from cls._products_from_state(entry, key)
        elif isinstance(value, dict):
            for child_key, child in value.items():
                yield from cls._products_from_state(child, str(child_key))

    @staticmethod
    def _first(record: dict, *keys: str):
        for key in keys:
            value = record.get(key)
            if value not in (None, "", [], {}):
                return value
        return None

    @classmethod
    def _price(cls, product: dict):
        value = cls._first(product, "price", "salePrice", "currentPrice", "formattedPrice")
        if isinstance(value, dict):
            value = cls._first(value, "value", "amount", "price", "formattedValue")
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return float(value)
        match = re.search(r"[0-9][0-9,]*(?:\.\d+)?", str(value or ""))
        return float(match.group(0).replace(",", "")) if match else None

    @classmethod
    def _currency(cls, product: dict, price):
        value = cls._first(product, "currency", "currencyIso", "currencyCode")
        if isinstance(value, dict):
            value = value.get("isoCode") or value.get("code")
        return value or ("USD" if price is not None else None)

    @classmethod
    def _image(cls, product: dict):
        value = cls._first(product, "imageUrl", "image", "primaryImage", "images", "galleryImages", "assets")
        if isinstance(value, str):
            return value
        if isinstance(value, dict):
            return value.get("url") or value.get("src") or value.get("imageUrl")
        if isinstance(value, list) and value:
            first = value[0]
            return first if isinstance(first, str) else first.get("url") or first.get("src") if isinstance(first, dict) else None
        return None

    @classmethod
    def _availability(cls, product: dict):
        value = cls._first(product, "availability", "availabilityStatus", "stockStatus", "stock")
        if isinstance(value, dict):
            if value.get("hasVariantInEcomStock"):
                return "variant_available"
            if "ecom" in value:
                return "available" if value["ecom"] else "unavailable"
        return value
