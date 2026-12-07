"""Balenciaga US listings from embedded product bootstrap records."""

from __future__ import annotations

import json
from urllib.parse import urljoin

import scrapy
from dotenv import dotenv_values

from common.spiders.base_listing_spider import BaseListingSpider
from common.spiders.balenciaga_categories import BALENCIAGA_CATEGORIES


class BalenciagaListingSpider(BaseListingSpider):
    name = "balenciaga_listing"
    allowed_domains = ["balenciaga.com", "www.balenciaga.com"]
    categories = BALENCIAGA_CATEGORIES
    custom_settings = {
        "FEED_EXPORT_FIELDS": [
            "item_id", "title", "url", "price", "currency", "brand",
            "image_url", "category", "color", "availability", "page",
            "position", "source", "raw", "timestamp",
        ],
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.proxy = dotenv_values(".env").get("SCRAPEOPS_PROXY")
        if not self.proxy:
            raise ValueError("SCRAPEOPS_PROXY must be configured in .env")
        self._seen: set[str] = set()

    async def start(self):
        entry = self.category_entry(self.category)
        target = self.url or self.category_url or (entry.get("url") if isinstance(entry, dict) else entry)
        if not target:
            raise ValueError(f"Unknown category {self.category!r}; choose one of {self.available_categories()}")
        yield scrapy.Request(
            target, callback=self.parse,
            headers={"user-agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/140.0.0.0 Safari/537.36", "accept-language": "en-US,en;q=0.9"},
            meta={"proxy": self.proxy, "category": self.category, "category_url": target, "page": 1},
        )

    def parse(self, response):
        if response.status != 200 or "Client Challenge" in response.text[:5000]:
            raise RuntimeError(f"Balenciaga category request failed or was challenged: HTTP {response.status}")
        tiles = response.xpath('//article[@data-component="productTile"]')
        if not tiles and int(response.meta.get("page", 1)) == 1:
            raise RuntimeError(f"Balenciaga bootstrap records were absent: {response.url}")
        for position, tile in enumerate(tiles, 1):
            encoded = tile.attrib.get("data-gtmproduct")
            try:
                record = json.loads(encoded) if encoded else None
            except (TypeError, json.JSONDecodeError):
                continue
            if not isinstance(record, dict):
                continue
            item_id = str(record.get("id") or tile.attrib.get("data-pid") or "").strip()
            if not item_id or item_id in self._seen:
                continue
            self._seen.add(item_id)
            href = tile.xpath('.//a[contains(@class,"c-product__swatchinfo")]/@data-href | .//a[contains(@class,"c-product__swatchinfo")]/@href | .//a[@href][1]/@href').get()
            image = tile.xpath('.//img[1]/@data-src').get() or tile.xpath('.//img[1]/@src').get()
            page = int(response.meta.get("page", 1))
            yield {
                "item_id": item_id,
                "title": record.get("name"),
                "url": urljoin(response.url, href) if href else None,
                "price": record.get("price"),
                "currency": record.get("currency") or "USD",
                "brand": record.get("brand"),
                "image_url": urljoin(response.url, image) if image else None,
                "category": record.get("category") or response.meta.get("category"),
                "color": record.get("color"),
                "availability": record.get("stock"),
                "page": page,
                "position": (page - 1) * 13 + position,
                "source": "balenciaga_product_bootstrap",
                "raw": record,
                "timestamp": self.get_timestamp(),
            }
        if response.meta.get("page", 1) < self.max_pages:
            next_url = response.css("button.c-loadmore__btn::attr(data-url)").get()
            if next_url:
                yield scrapy.Request(
                    urljoin(response.url, next_url), callback=self.parse,
                    headers={"user-agent": response.request.headers.get("User-Agent", b"Mozilla/5.0").decode(), "accept-language": "en-US,en;q=0.9"},
                    meta={**response.meta, "proxy": self.proxy, "page": int(response.meta["page"]) + 1},
                )
