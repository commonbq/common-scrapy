from __future__ import annotations

"""Toys“R”Us Shopify collection listings from the first-party products API only."""

import json
from urllib.parse import urlencode

import scrapy

from common.spiders.base_listing_spider import BaseListingSpider
from common.spiders.toysrus_categories import TOYSRUS_CATEGORIES


class ToysrusListingSpider(BaseListingSpider):
    name = "toysrus_listing"
    allowed_domains = ["toysrus.com", "www.toysrus.com"]
    categories = TOYSRUS_CATEGORIES
    PAGE_SIZE = 250

    custom_settings = {
        "FEED_EXPORT_FIELDS": [
            "item_id", "title", "url", "vendor", "product_type", "price",
            "currency", "available", "image_url", "category", "category_name",
            "page", "position", "source", "raw",
        ],
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.page_size = min(int(kwargs.get("page_size") or self.PAGE_SIZE), self.PAGE_SIZE)
        self._seen: set[str] = set()

    def start_requests(self):
        entry = self.category_entry(self.category)
        if not entry:
            raise ValueError(f"Unknown category {self.category!r}; available: {', '.join(self.available_categories())}")
        yield self._api_request(entry, page=1)

    def _api_request(self, entry, *, page):
        query = urlencode({"limit": self.page_size, "page": page})
        url = entry["url"].rstrip("/") + "/products.json?" + query
        return scrapy.Request(url, callback=self.parse_api, headers={"accept": "application/json"}, meta={"entry": entry, "page": page})

    def parse_api(self, response):
        if response.status != 200:
            raise RuntimeError(f"Toys“R”Us products API returned HTTP {response.status}: {response.url}")
        try:
            products = json.loads(response.text)["products"]
        except (ValueError, KeyError, TypeError) as exc:
            raise RuntimeError(f"Unexpected Toys“R”Us products API response: {response.url}") from exc
        if not isinstance(products, list):
            raise RuntimeError(f"Toys“R”Us products API products is not a list: {response.url}")
        entry, page = response.meta["entry"], int(response.meta["page"])
        for position, product in enumerate(products, 1):
            item_id = str(product.get("id") or "")
            if not item_id or item_id in self._seen:
                continue
            self._seen.add(item_id)
            variant = next(iter(product.get("variants") or []), {})
            images = product.get("images") or []
            yield {
                "item_id": item_id, "title": product.get("title"),
                "url": f"https://www.toysrus.com/products/{product.get('handle')}" if product.get("handle") else None,
                "vendor": product.get("vendor"), "product_type": product.get("product_type"),
                "price": variant.get("price"), "currency": "USD",
                "available": any(v.get("available") for v in product.get("variants") or []),
                "image_url": (images[0].get("src") if images else None),
                "category": self.category, "category_name": entry["name"],
                "page": page, "position": position,
                "source": "toysrus_shopify_products_api", "raw": product,
            }
        if products and len(products) >= self.page_size and page < self.max_pages:
            yield self._api_request(entry, page=page + 1)
