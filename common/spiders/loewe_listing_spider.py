"""LOEWE USA listings from the server-hydrated React Query catalog state."""

from __future__ import annotations

import json
from urllib.parse import urlsplit

import scrapy
from dotenv import dotenv_values

from common.spiders.base_listing_spider import BaseListingSpider
from common.spiders.loewe_categories import LOEWE_CATEGORIES


class LoeweListingSpider(BaseListingSpider):
    name = "loewe_listing"
    allowed_domains = ["loewe.com"]
    categories = LOEWE_CATEGORIES

    custom_settings = {
        "FEED_EXPORT_FIELDS": [
            "product_id", "title", "url", "price", "currency", "image_url",
            "availability", "category", "category_url", "page", "position",
            "source", "timestamp",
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
            meta={"proxy": self.proxy, "category": self.category, "category_url": target},
            headers={
                "user-agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
                "accept-language": "en-US,en;q=0.9",
            },
        )

    @staticmethod
    def _search_rows(response):
        marker = '"__PRELOADED_STATE__":'
        offset = response.text.find(marker)
        if offset < 0:
            return None
        decoder = json.JSONDecoder()
        try:
            state, _ = decoder.raw_decode(response.text[offset + len(marker):])
        except json.JSONDecodeError:
            return None
        path = urlsplit(response.url).path
        queries = state.get("__reactQuery", {}).get("queries", [])
        for query in queries:
            key = query.get("queryKey") or []
            if len(key) < 2 or key[0] != "PRODUCT_SEARCH" or key[1] != path:
                continue
            data = (query.get("state") or {}).get("data") or {}
            pages = data.get("pages") or []
            return [row for page in pages for row in page.get("hits", [])]
        return None

    def parse(self, response):
        if response.status != 200:
            raise RuntimeError(f"LOEWE category page returned HTTP {response.status}: {response.url}")
        rows = self._search_rows(response)
        if not rows:
            raise RuntimeError(f"LOEWE React Query bootstrap contained no product search rows: {response.url}")
        for position, row in enumerate(rows, 1):
            product_id = row.get("productId")
            if not product_id:
                continue
            image = row.get("c_imageURL") or (row.get("image") or {}).get("link")
            yield {
                "product_id": product_id,
                "title": row.get("productName") or (row.get("image") or {}).get("title"),
                "url": response.urljoin(row.get("c_productDetailPageURL") or ""),
                "price": row.get("price"),
                "currency": row.get("currency") or "USD",
                "image_url": response.urljoin(image) if image else None,
                "availability": row.get("c_availabilityStatus") or ("available" if row.get("orderable") else None),
                "category": response.meta["category"],
                "category_url": response.meta["category_url"],
                "page": 1,
                "position": position,
                "source": "loewe_react_query_bootstrap",
                "timestamp": self.job_timestamp,
            }
