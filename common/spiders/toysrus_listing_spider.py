from __future__ import annotations

"""Toys“R”Us products from Shopify's collection products JSON API."""

import scrapy

from common.spiders.base_listing_spider import BaseListingSpider
from common.spiders.toysrus_categories import TOYSRUS_CATEGORIES


class ToysRUsListingSpider(BaseListingSpider):
    name = "toysrus_listing"
    allowed_domains = ["toysrus.com", "www.toysrus.com"]
    categories = TOYSRUS_CATEGORIES
    custom_settings = {
        "FEED_EXPORT_FIELDS": [
            "category", "category_name", "category_url", "item_id", "title",
            "url", "price", "currency", "image_url", "vendor", "product_type",
            "sku", "variant_id", "page", "position", "source_url", "source",
            "raw", "timestamp",
        ],
    }
    max_pages = 10

    def start_requests(self):
        entry = self.category_entry(self.category) if self.category else next(self.iter_categories())
        self._seen = set()
        yield self._request(entry["url"], entry["category"], entry.get("name", entry["category"]), 1)

    def _request(self, category_url, category, name, page):
        url = category_url.rstrip("/") + f"/products.json?limit=250&page={page}"
        return scrapy.Request(url, callback=self.parse_listing, meta={
            "category": category, "category_name": name,
            "category_url": category_url, "page": page,
        })

    def parse_listing(self, response):
        if response.status >= 400:
            raise RuntimeError(f"Toys“R”Us collection API failed: HTTP {response.status} {response.url}")
        try:
            products = response.json().get("products")
        except Exception as exc:
            raise RuntimeError(f"Invalid Toys“R”Us collection API response at {response.url}") from exc
        if not isinstance(products, list):
            raise RuntimeError(f"No products array in Toys“R”Us API response at {response.url}")
        for position, product in enumerate(products, 1):
            item_id = product.get("id")
            if not item_id or str(item_id) in self._seen:
                continue
            self._seen.add(str(item_id))
            variants = product.get("variants") or [{}]
            variant = variants[0]
            images = product.get("images") or [{}]
            image = images[0].get("src") if images else None
            handle = product.get("handle")
            yield {
                "category": response.meta["category"], "category_name": response.meta["category_name"],
                "category_url": response.meta["category_url"], "item_id": item_id,
                "title": product.get("title"),
                "url": response.urljoin(f"/products/{handle}"),
                "price": variant.get("price"), "currency": "USD", "image_url": image,
                "vendor": product.get("vendor"), "product_type": product.get("product_type"),
                "sku": variant.get("sku"), "variant_id": variant.get("id"),
                "page": response.meta["page"], "position": position,
                "source_url": response.url, "source": "toysrus_shopify_collection_api",
                "raw": product, "timestamp": self.get_timestamp().isoformat(),
            }
        if products and len(products) >= 250 and response.meta["page"] < self.max_pages:
            yield self._request(response.meta["category_url"], response.meta["category"],
                                response.meta["category_name"], response.meta["page"] + 1)
