from __future__ import annotations

import json
from typing import Any
from urllib.parse import unquote

import scrapy
from dotenv import dotenv_values

from common.spiders.base_listing_spider import BaseListingSpider
from common.spiders.instacart_categories import INSTACART_CATEGORIES


class InstacartListingSpider(BaseListingSpider):
    """Instacart product listings linked from the page's Apollo cache."""

    name = "instacart_listing"
    allowed_domains = ["instacart.com", "www.instacart.com"]
    categories = INSTACART_CATEGORIES
    custom_settings = {
        "FEED_EXPORT_FIELDS": [
            "category", "item_id", "product_id", "legacy_id", "title", "size",
            "url", "price", "currency", "image_url", "retailer_id", "store_id", "category_url",
            "position", "source_url", "source", "raw",
        ],
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.proxy = dotenv_values(".env").get("SCRAPEOPS_PROXY")
        if not self.proxy:
            raise ValueError("SCRAPEOPS_PROXY must be configured in .env")

    async def start(self):
        entry = self.category_entry(self.category)
        target = self.url or self.category_url or (entry["url"] if entry else None)
        if not target:
            raise ValueError(
                f"Unknown category {self.category!r}; choose one of {self.available_categories()}"
            )
        yield scrapy.Request(
            target,
            callback=self.parse,
            headers={
                "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
                "Accept-Language": "en-US,en;q=0.9",
            },
            meta={"proxy": self.proxy, "category": self.category, "category_url": target},
        )

    @staticmethod
    def _cache(response) -> dict[str, Any]:
        raw = response.xpath('string(//script[@id="node-apollo-state"])').get()
        if not raw:
            raise ValueError("Instacart response did not contain node-apollo-state")
        try:
            cache = json.loads(unquote(raw))
        except (json.JSONDecodeError, TypeError) as exc:
            raise ValueError("Instacart node-apollo-state was not valid URL-encoded JSON") from exc
        if not isinstance(cache, dict):
            raise ValueError("Instacart Apollo cache was not an object")
        return cache

    @staticmethod
    def _collection(cache: dict[str, Any], category_url: str) -> dict[str, Any]:
        # Collection products are keyed by serialized GraphQL variables. Select
        # only the collection whose slug is linked to the requested hub route.
        route = category_url.rstrip("/").rsplit("/", 1)[-1]
        slug = route.rsplit("-", 1)[-1] if route[:1].isdigit() else route
        candidates = []
        for query, value in (cache.get("ShopHubCollectionProducts") or {}).items():
            try:
                variables = json.loads(query)
            except (TypeError, json.JSONDecodeError):
                continue
            if slug not in str(variables.get("slug", "")):
                continue
            products = value.get("collectionProducts") if isinstance(value, dict) else None
            if isinstance(products, dict) and products.get("itemIds"):
                candidates.append(products)
        if not candidates:
            raise ValueError(f"Instacart Apollo cache has no linked collection for {category!r}")
        # The selected category may hydrate more than one retailer collection;
        # keep their existing cache order while deduplicating IDs below.
        return {"collections": candidates}

    def parse(self, response):
        if response.status != 200:
            raise RuntimeError(f"Instacart listing returned HTTP {response.status}: {response.url}")
        cache = self._cache(response)
        result = self._collection(cache, response.meta["category_url"])
        emitted = set()
        position = 0
        for collection in result["collections"]:
            items_by_id = {
                row.get("id"): row
                for row in collection.get("items", [])
                if isinstance(row, dict) and row.get("id")
            }
            for item_id in collection.get("itemIds", []):
                item = items_by_id.get(item_id)
                # Never emit unrelated entries from the page-wide cache.
                if not item or item_id in emitted:
                    continue
                product_id = item.get("productId")
                if not product_id:
                    continue
                emitted.add(item_id)
                position += 1
                view = item.get("viewSection") or {}
                image = view.get("itemImage") or {}
                details = view.get("trackingProperties", {}).get("element_details", {})
                # Price is not part of this hydration query; do not infer it
                # from rendered text or request a second data source.
                yield {
                    "category": response.meta["category"],
                    "item_id": item_id,
                    "product_id": str(product_id),
                    "legacy_id": item.get("legacyId"),
                    "title": item.get("name"),
                    "size": item.get("size"),
                    "url": f"https://www.instacart.com/store/item/{product_id}",
                    "price": None,
                    "currency": "USD",
                    "image_url": image.get("url"),
                    "retailer_id": details.get("retailer_id"),
                    "store_id": details.get("retailer_location_id"),
                    "category_url": response.meta["category_url"],
                    "position": position,
                    "source_url": response.url,
                    "source": "instacart_apollo_bootstrap",
                    "raw": item,
                }
        if position == 0:
            raise ValueError(f"Instacart linked collection contained no hydrated products: {response.url}")
