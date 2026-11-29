from __future__ import annotations

import json
import re
from urllib.parse import urlencode, urlsplit, urlunsplit, parse_qsl

import scrapy
from scrapy.exceptions import CloseSpider

from common.spiders.ashley_categories import ASHLEY_CATEGORIES
from common.spiders.base_listing_spider import BaseListingSpider

BOOTSTRAP_RE = re.compile(r"var\s+virtualPageViewEvent\s*=\s*(\[.*?\])\s*;", re.S)
SOURCE = "ashley_virtual_pageview_bootstrap"


class AshleyListingSpider(BaseListingSpider):
    """Ashley catalog products from its analytics page-view bootstrap only."""

    name = "ashley_listing"
    allowed_domains = ["ashleyfurniture.com", "www.ashleyfurniture.com"]
    categories = ASHLEY_CATEGORIES
    page_size = 24

    custom_settings = {
        "HTTPERROR_ALLOW_ALL": True,
        "FEED_EXPORT_FIELDS": [
            "category", "category_name", "category_url", "item_id", "title",
            "brand", "variant", "price", "original_price", "discount",
            "currency", "product_url", "page", "position", "source_url",
            "source", "raw", "timestamp",
        ],
    }

    def start_requests(self):
        entry = self.category_entry(self.category) if self.category else next(self.iter_categories())
        if not entry:
            raise ValueError(f"Unknown Ashley category {self.category!r}")
        self._entry = entry
        yield self._request(entry["url"], 1)

    def _request(self, url, page):
        parts = urlsplit(url)
        params = dict(parse_qsl(parts.query, keep_blank_values=True))
        params.update(start=(page - 1) * self.page_size, sz=self.page_size)
        return scrapy.Request(urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(params), parts.fragment)), callback=self.parse, meta={"page": page}, dont_filter=True)

    def parse(self, response):
        if response.status != 200:
            raise CloseSpider(f"Ashley category returned HTTP {response.status}: {response.url}")
        match = BOOTSTRAP_RE.search(response.text)
        if not match:
            raise RuntimeError("Ashley page has no virtualPageViewEvent bootstrap")
        try:
            events = json.loads(match.group(1))
        except json.JSONDecodeError as exc:
            raise RuntimeError("Ashley page-view bootstrap is invalid JSON") from exc
        products = next((event.get("ecommerce", {}).get("items", []) for event in events if isinstance(event, dict) and event.get("ecommerce", {}).get("items")), [])
        if not products:
            raise RuntimeError(f"Ashley page-view bootstrap has no products: {response.url}")
        page = response.meta["page"]
        for position, product in enumerate(products, 1):
            price = product.get("price")
            original = product.get("price_before_discount")
            yield {
                "category": self._entry["category"], "category_name": self._entry.get("name"),
                "category_url": self._entry["url"], "item_id": product.get("item_id"),
                "title": product.get("item_title"), "brand": product.get("item_brand"),
                "variant": product.get("item_variant"), "price": price,
                "original_price": original, "discount": product.get("discount"),
                "currency": "USD", "product_url": None, "page": page,
                "position": position, "source_url": response.url, "source": SOURCE,
                "raw": product, "timestamp": self.job_timestamp,
            }
        if page < self.max_pages and len(products) == self.page_size:
            yield self._request(self._entry["url"], page + 1)
