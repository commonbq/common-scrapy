"""Ashley Furniture listings from the storefront's product-tile analytics bootstrap."""

from __future__ import annotations

import json
import re
from typing import Iterable
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

import scrapy

from common.spiders.ashley_categories import ASHLEY_CATEGORIES
from common.spiders.base_listing_spider import BaseListingSpider


class AshleyListingSpider(BaseListingSpider):
    name = "ashley_listing"
    allowed_domains = ["ashleyfurniture.com", "www.ashleyfurniture.com"]
    categories = ASHLEY_CATEGORIES

    custom_settings = {
        "CONCURRENT_REQUESTS_PER_DOMAIN": 1,
        "DOWNLOAD_DELAY": 1,
        "FEED_EXPORT_FIELDS": [
            "item_id", "master_id", "variation_id", "title", "brand", "url",
            "image_url", "price", "tracking_price", "display_price", "unit_price", "currency",
            "availability", "category", "page", "position", "timestamp", "source", "raw",
        ],
    }
    headers = {
        "accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "accept-language": "en-US,en;q=0.9",
        "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36",
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not (self.category or self.category_url or self.url):
            raise ValueError("Provide category, category_url, or url")
        self._seen: set[str] = set()

    def start_requests(self) -> Iterable[scrapy.Request]:
        yield self._request(self.resolve_target_url(), 1)

    def _request(self, url: str, page: int) -> scrapy.Request:
        return scrapy.Request(self._page_url(url, page), headers=self.headers,
                              callback=self.parse, meta={"page": page}, dont_filter=True)

    @staticmethod
    def _page_url(url: str, page: int) -> str:
        parts = urlsplit(url)
        query = [(k, v) for k, v in parse_qsl(parts.query) if k not in {"start", "sz"}]
        if page > 1:
            query.extend((("start", str((page - 1) * 30)), ("sz", "30")))
        return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))

    def parse(self, response: scrapy.http.Response):
        if response.status != 200:
            raise RuntimeError(f"Ashley Furniture returned HTTP {response.status}: {response.url}")
        tiles = response.css("ul#search-result-items > li.grid-tile")
        if not tiles:
            raise RuntimeError(f"Ashley page contained no product tiles: {response.url}")
        page = int(response.meta.get("page", 1))
        emitted = 0
        for position, tile in enumerate(tiles, 1):
            master_id = tile.attrib.get("data-cnstrc-item-id")
            variation_id = tile.attrib.get("data-cnstrc-item-variation-id") or tile.css(".product-tile::attr(data-itemid)").get()
            product_id = variation_id or master_id
            if not product_id or product_id in self._seen:
                continue
            # data-gtmdata is the storefront's serialized product analytics bootstrap.
            gtm_raw = tile.css("a.thumb-link::attr(data-gtmdata)").get() or "{}"
            try:
                analytics = json.loads(gtm_raw)
            except (TypeError, json.JSONDecodeError):
                analytics = {}
            # Product properties come from this one serialized bootstrap source;
            # skip tiles without it rather than switching to rendered-card parsing.
            title = analytics.get("name")
            href = analytics.get("productURL")
            image = analytics.get("imageUrl")
            if not title or not href:
                continue
            self._seen.add(product_id)
            price_set = tile.css(".price-set::text").get()
            unit_match = re.search(r"\$\s*([\d,.]+)", price_set or "")
            tracking_price = tile.attrib.get("data-cnstrc-item-price") or analytics.get("price")
            try:
                tracking_price = float(tracking_price) if tracking_price is not None else None
            except (ValueError, TypeError):
                tracking_price = None
            try:
                unit_price = float(unit_match.group(1).replace(",", "")) if unit_match else None
            except ValueError:
                unit_price = None
            display_price = " ".join(tile.css(".sale-price::text, .price-set::text").getall())
            raw = {"master_id": master_id, "variation_id": variation_id, "analytics": analytics,
                   "display_price": display_price}
            yield {
                "item_id": product_id, "master_id": master_id, "variation_id": variation_id,
                "title": title.strip(), "brand": analytics.get("brand") or "Ashley",
                "url": urljoin(response.url, href), "image_url": urljoin(response.url, image) if image else None,
                "price": tracking_price, "tracking_price": tracking_price, "display_price": display_price, "unit_price": unit_price,
                "currency": "USD", "availability": analytics.get("dimension14"),
                "category": self.category or "custom", "page": page, "position": position,
                "timestamp": self.get_timestamp(), "source": "ashley_product_tile_bootstrap", "raw": raw,
            }
            emitted += 1
        if emitted and len(tiles) >= 30 and page < self.max_pages:
            yield self._request(response.url, page + 1)
