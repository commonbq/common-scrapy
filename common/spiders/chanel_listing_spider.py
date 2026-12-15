from __future__ import annotations

"""CHANEL US product listings parsed from the products-grid bootstrap state."""

import json
from collections.abc import Iterable
from datetime import datetime

import scrapy

from common.spiders.base_listing_spider import BaseListingSpider
from common.spiders.chanel_categories import CHANEL_CATEGORIES


class ChanelListingSpider(BaseListingSpider):
    name = "chanel_listing"
    allowed_domains = ["chanel.com", "www.chanel.com"]
    categories = CHANEL_CATEGORIES

    custom_settings = {
        "FEED_EXPORT_FIELDS": [
            "product_id",
            "name",
            "description",
            "category",
            "subcategory",
            "collection",
            "material",
            "color",
            "url",
            "image",
            "position",
            "page",
            "currency",
            "price",
            "source",
            "timestamp",
            "raw",
        ]
    }

    @staticmethod
    def _localized(value):
        if isinstance(value, dict):
            return value.get("currentLanguage") or value.get("en") or value.get("en_US")
        return value

    def start_requests(self) -> Iterable[scrapy.Request]:
        selected = self.category_targets(self.category)
        if not selected:
            raise ValueError(
                f"Unknown category '{self.category}'. Available: "
                f"{', '.join(self.available_categories())}"
            )
        for category, url in selected.items():
            yield scrapy.Request(
                url,
                callback=self.parse,
                meta={"category": category, "listing_url": url},
                headers={"Accept-Language": "en-US,en;q=0.9"},
            )

    def parse(self, response):
        # Product rows are provided by the page's first-party products-grid
        # microfrontend bootstrap. Do not fall back to rendered cards or JSON-LD.
        props = response.xpath('//div[@id="mf-root"]/@data-props').get()
        if not props:
            self.logger.error("Missing products-grid bootstrap at %s", response.url)
            return
        try:
            state = json.loads(props)["data"]
            groups = state["products"]
            page = state.get("page", {})
        except (ValueError, KeyError, TypeError) as exc:
            self.logger.error("Invalid products-grid bootstrap at %s: %s", response.url, exc)
            return

        category = response.meta["category"]
        position = 0
        seen = set()
        for group in groups:
            collection = self._localized(group.get("groupingLabel"))
            for product in group.get("elements", []):
                product_id = product.get("productId")
                if not product_id or product_id in seen:
                    continue
                seen.add(product_id)
                position += 1
                images = []
                for entry in product.get("multiImage", []):
                    asset = entry.get("desktopAsset") or entry.get("mobileAsset") or {}
                    file_ref = asset.get("fileReference") or {}
                    image_url = (file_ref.get("baseUrl") or "") + (file_ref.get("src") or "")
                    if image_url and image_url not in images:
                        images.append(image_url)
                yield {
                    "product_id": product_id,
                    "name": self._localized(product.get("name")),
                    "description": product.get("description"),
                    "category": category,
                    "subcategory": self._localized(product.get("categoryLabel")),
                    "collection": self._localized(product.get("collection")) or collection,
                    "material": self._localized(product.get("fabricLabel")),
                    "color": self._localized(product.get("colorLabel")),
                    "url": product.get("link"),
                    "image": images,
                    "position": position,
                    "page": (page.get("number", 0) + 1) if isinstance(page, dict) else 1,
                    "currency": "USD",
                    "price": None,
                    "source": "chanel_products_grid_bootstrap",
                    "timestamp": datetime.utcnow().isoformat(),
                    "raw": product,
                }
