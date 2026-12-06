"""TikTok Shop US listings from the server-hydrated category product state."""

from __future__ import annotations

import json

import scrapy
from dotenv import dotenv_values

from common.spiders.base_listing_spider import BaseListingSpider
from common.spiders.tiktok_categories import TIKTOK_CATEGORIES


class TiktokListingSpider(BaseListingSpider):
    name = "tiktok_listing"
    allowed_domains = ["shop.tiktok.com"]
    categories = {"all": TIKTOK_CATEGORIES}

    custom_settings = {
        "FEED_EXPORT_FIELDS": [
            "product_id", "title", "url", "price", "original_price", "currency",
            "image_url", "rating", "review_count", "sold_count", "category",
            "category_url", "page", "position", "source", "timestamp",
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
            target, callback=self.parse,
            meta={"proxy": self.proxy, "category": self.category, "category_url": target},
            headers={
                "user-agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
                "accept-language": "en-US,en;q=0.9",
            },
        )

    @staticmethod
    def _product_rows(response):
        """Read the product grid exclusively from TikTok's SSR route state."""
        script = response.css('script#__MODERN_ROUTER_DATA__::text').get()
        if not script:
            return None
        try:
            state = json.loads(script)
        except json.JSONDecodeError:
            return None
        loader_data = state.get("loaderData") or {}
        route = next((value for key, value in loader_data.items() if key.endswith("/page") and isinstance(value, dict)), None)
        if not route:
            return None
        config = route.get("page_config") or {}
        for component in config.get("components_map", []):
            data = component.get("component_data") or {}
            products = data.get("categoryProductsData") or {}
            rows = products.get("productList")
            if isinstance(rows, list):
                return rows
        return None

    def parse(self, response):
        if response.status != 200:
            raise RuntimeError(f"TikTok category returned HTTP {response.status}: {response.url}")
        rows = self._product_rows(response)
        if not rows:
            raise RuntimeError(f"TikTok SSR route state contained no products: {response.url}")
        for position, row in enumerate(rows, 1):
            product_id = row.get("product_id")
            if not product_id:
                continue
            price = row.get("product_price_info") or {}
            image = row.get("image") or {}
            images = image.get("url_list") or []
            rating = row.get("rate_info") or {}
            sold = row.get("sold_info") or {}
            yield {
                "product_id": str(product_id),
                "title": row.get("title"),
                "url": f"https://shop.tiktok.com/us/pdp/{product_id}",
                "price": price.get("sale_price_decimal"),
                "original_price": price.get("origin_price_decimal"),
                "currency": price.get("currency_name") or "USD",
                "image_url": images[0] if images else None,
                "rating": rating.get("score"),
                "review_count": rating.get("review_count"),
                "sold_count": sold.get("sold_count"),
                "category": response.meta["category"],
                "category_url": response.meta["category_url"],
                "page": 1,
                "position": position,
                "source": "tiktok_ssr_bootstrap",
                "timestamp": self.job_timestamp,
            }
