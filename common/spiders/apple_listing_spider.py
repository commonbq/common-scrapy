"""Apple Store model configurations from PRODUCT_SELECTION_BOOTSTRAP."""

from __future__ import annotations

import html
import json
import re

import scrapy
from dotenv import dotenv_values

from common.spiders.apple_categories import APPLE_CATEGORIES
from common.spiders.base_listing_spider import BaseListingSpider


class AppleListingSpider(BaseListingSpider):
    name = "apple_listing"
    allowed_domains = ["apple.com"]
    categories = APPLE_CATEGORIES

    custom_settings = {
        "FEED_EXPORT_FIELDS": [
            "item_id", "title", "url", "price", "currency", "image_url",
            "availability", "category", "category_url", "variant", "page",
            "position", "source", "timestamp",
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
            raise ValueError(f"Unknown category {self.category!r}; choose one of {self.available_categories()}")
        yield scrapy.Request(
            target,
            callback=self.parse,
            meta={"proxy": self.proxy, "category": self.category, "category_url": target},
            headers={"user-agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36", "accept-language": "en-US,en;q=0.9"},
        )

    @staticmethod
    def _assignment(response, pattern):
        match = re.search(pattern, response.text)
        if not match:
            return None
        try:
            return json.JSONDecoder().raw_decode(response.text[match.end():])[0]
        except json.JSONDecodeError:
            return None

    def parse(self, response):
        if response.status != 200:
            raise RuntimeError(f"Apple selection page returned HTTP {response.status}: {response.url}")
        data = self._assignment(response, r"productSelectionData:\s*")
        header = self._assignment(response, r"window\.pageLevelData\.productHeader\s*=\s*")
        if not data or not data.get("products"):
            raise RuntimeError(f"Apple product selection bootstrap contained no configurations: {response.url}")
        title = (header or {}).get("productName")
        seen = set()
        for position, product in enumerate(data["products"], 1):
            part_number = product.get("btrOrFdPartNumber") or product.get("aosContainerPartNumber")
            if not part_number or part_number in seen:
                continue
            seen.add(part_number)
            dimensions = product.get("dimensions") or {}
            variant = {}
            image = None
            for dimension, value in dimensions.items():
                display = (data.get("mainDisplayValues") or {}).get(dimension, {}).get(value, {})
                raw_label = display.get("header") or value
                clean_label = html.unescape(re.sub(r"<[^>]+>", "", raw_label.split("<div", 1)[0]))
                clean_label = re.sub(r"\s*Footnote\s*\d+", "", clean_label).replace("\xa0", " ").strip()
                variant[dimension] = clean_label
                sources = ((display.get("image") or {}).get("sources") or [])
                if not image and sources:
                    image = sources[0].get("srcSet")
            yield {
                "item_id": part_number,
                "title": title,
                "url": response.url,
                "price": None,
                "currency": "USD",
                "image_url": image,
                "availability": "COMING_SOON" if product.get("isComingSoon") else "AVAILABLE_FOR_CONFIGURATION",
                "category": response.meta["category"],
                "category_url": response.meta["category_url"],
                "variant": variant,
                "page": 1,
                "position": position,
                "source": "apple_product_selection_bootstrap",
                "timestamp": self.job_timestamp,
            }
