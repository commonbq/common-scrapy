from __future__ import annotations

"""Sam's Club listings from the server-hydrated Next.js page state."""

import json
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import scrapy
from scrapy.exceptions import CloseSpider

from common.spiders.base_listing_spider import BaseListingSpider
from common.spiders.samsclub_categories import SAMSCLUB_CATEGORIES

NEXT_DATA_RE = re.compile(
    r'<script[^>]+id=["\']__NEXT_DATA__["\'][^>]*>(.*?)</script>', re.S
)
SOURCE = "samsclub_next_data_bootstrap"


class SamsClubListingSpider(BaseListingSpider):
    name = "samsclub_listing"
    allowed_domains = ["samsclub.com", "www.samsclub.com"]
    categories = SAMSCLUB_CATEGORIES

    custom_settings = {
        "HTTPERROR_ALLOW_ALL": True,
        "FEED_EXPORT_FIELDS": [
            "category", "category_name", "category_url", "item_id", "us_item_id",
            "title", "brand", "product_type", "price", "original_price",
            "currency", "image_url", "product_url", "availability", "page",
            "position", "source_url", "source", "raw", "timestamp",
        ],
    }

    async def start(self):
        entry = (
            self.category_entry(self.category)
            if self.category
            else next(self.iter_categories())
        )
        if not entry:
            raise ValueError(f"Unknown Sam's Club category {self.category!r}")
        self._entry = entry
        yield self._request(entry["url"], 1)

    def _request(self, url: str, page: int):
        parts = urlsplit(url)
        query = dict(parse_qsl(parts.query, keep_blank_values=True))
        query["page"] = str(page)
        paged_url = urlunsplit(
            (parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment)
        )
        return scrapy.Request(paged_url, callback=self.parse, meta={"page": page}, dont_filter=True)

    def parse(self, response):
        if response.status != 200:
            raise CloseSpider(f"Sam's Club category returned HTTP {response.status}: {response.url}")
        match = NEXT_DATA_RE.search(response.text)
        if not match:
            raise RuntimeError("Sam's Club page has no __NEXT_DATA__ bootstrap")
        try:
            page_data = json.loads(match.group(1))["props"]["pageProps"]
            search = page_data["initialData"]["searchResult"]
        except (json.JSONDecodeError, KeyError, TypeError) as exc:
            raise RuntimeError("Sam's Club __NEXT_DATA__ has no listing state") from exc

        items = [
            item
            for stack in search.get("itemStacks", [])
            for item in (stack.get("items") or [])
            if isinstance(item, dict) and (item.get("id") or item.get("usItemId"))
        ]
        if not items:
            raise RuntimeError(f"Sam's Club listing bootstrap has no products: {response.url}")

        page = response.meta["page"]
        for position, product in enumerate(items, 1):
            price_info = product.get("priceInfo") or {}
            image_info = product.get("imageInfo") or {}
            image_url = image_info.get("thumbnailUrl")
            canonical_url = product.get("canonicalUrl")
            # The hydrated numeric field is sometimes zero even though the
            # same product record has a concrete linePrice string.
            line_price = re.search(
                r"\d[\d,]*(?:\.\d{1,2})?", str(price_info.get("linePrice") or "")
            )
            price = (
                float(line_price.group(0).replace(",", ""))
                if line_price
                else price_info.get("minPrice")
            )
            yield {
                "category": self._entry["category"],
                "category_name": self._entry.get(
                    "name", self._entry["category"].replace("_", " ").title()
                ),
                "category_url": self._entry["url"],
                "item_id": product.get("id"), "us_item_id": product.get("usItemId"),
                "title": product.get("name"), "brand": product.get("brand"),
                "product_type": product.get("type"),
                "price": price,
                "original_price": price_info.get("wasPrice"),
                "currency": "USD", "image_url": response.urljoin(image_url) if image_url else None,
                "product_url": response.urljoin(canonical_url) if canonical_url else None,
                "availability": (product.get("availabilityStatusV2") or {}).get("display"),
                "page": page, "position": position, "source_url": response.url,
                "source": SOURCE, "raw": product, "timestamp": self.job_timestamp,
            }

        pagination = search.get("paginationV2") or {}
        max_page = pagination.get("maxPage", 1)
        try:
            max_page = int(max_page)
        except (TypeError, ValueError):
            max_page = 1
        if page < min(max_page, self.max_pages):
            yield self._request(self._entry["url"], page + 1)
