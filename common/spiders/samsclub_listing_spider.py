from __future__ import annotations

"""Sam's Club product listings parsed exclusively from Next.js bootstrap state."""

import json
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import scrapy

from common.spiders.base_listing_spider import BaseListingSpider
from common.spiders.samsclub_categories import SAMCLUB_CATEGORIES


class SamsClubListingSpider(BaseListingSpider):
    name = "samsclub_listing"
    allowed_domains = ["samsclub.com", "www.samsclub.com"]
    categories = SAMCLUB_CATEGORIES

    custom_settings = {
        "HTTPERROR_ALLOW_ALL": True,
        "FEED_EXPORT_FIELDS": [
            "category", "category_name", "category_url", "item_id", "us_item_id",
            "title", "brand", "product_type", "url", "image_url", "price",
            "original_price", "savings", "unit_price", "currency", "rating",
            "review_count", "availability", "page", "position", "total_count",
            "source_url", "source", "raw", "timestamp",
        ],
    }

    async def start(self):
        entry = self.category_entry(self.category) if self.category else self.iter_categories().__next__()
        yield self._request(entry["url"], entry["category"], entry.get("name", entry["category"]), 1)

    def _request(self, category_url: str, category: str, name: str, page: int):
        parts = urlsplit(category_url)
        query = dict(parse_qsl(parts.query))
        if page > 1:
            query.update(page=str(page), ps="45")
        url = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))
        return scrapy.Request(url, callback=self.parse_listing, meta={
            "category": category, "category_name": name, "category_url": category_url, "page": page,
        }, dont_filter=True)

    @staticmethod
    def _get(data: dict[str, Any], path: tuple[str, ...], default=None):
        value: Any = data
        for key in path:
            if not isinstance(value, dict):
                return default
            value = value.get(key)
        return default if value is None else value

    def parse_listing(self, response):
        if response.status >= 400:
            raise RuntimeError(f"Sam's Club category request failed: HTTP {response.status} {response.url}")
        scripts = response.css('script#__NEXT_DATA__::text').getall()
        if not scripts:
            raise RuntimeError(f"Sam's Club page has no __NEXT_DATA__ bootstrap: {response.url}")
        data = json.loads(scripts[0])
        products = self._get(data, ("props", "pageProps", "initialData", "searchResult", "itemStacks"), [])
        if not products:
            raise RuntimeError(f"Sam's Club bootstrap has no searchResult itemStacks: {response.url}")
        stack = products[0] if products else {}
        items = stack.get("items", []) if isinstance(stack, dict) else []
        page = int(response.meta["page"])
        total = stack.get("totalCount") or self._get(data, ("props", "pageProps", "initialData", "searchResult", "totalCount"))
        for position, product in enumerate(items, 1):
            if not isinstance(product, dict):
                continue
            prices = product.get("priceInfo") or {}
            image = product.get("imageInfo") or product.get("image") or {}
            image_url = (image.get("url") or image.get("thumbnailUrl")) if isinstance(image, dict) else image
            image_url = image_url or product.get("image")
            yield {
                "category": response.meta["category"], "category_name": response.meta["category_name"],
                "category_url": response.meta["category_url"], "item_id": product.get("id"),
                "us_item_id": product.get("usItemId"), "title": product.get("name"),
                "brand": product.get("brand"), "product_type": product.get("type"),
                "url": response.urljoin(product.get("canonicalUrl", "")), "image_url": image_url,
                "price": prices.get("linePrice") or prices.get("itemPrice"),
                "original_price": prices.get("itemPrice"), "savings": prices.get("savings"),
                "unit_price": prices.get("unitPrice"), "currency": "USD",
                "rating": product.get("averageRating"), "review_count": product.get("numberOfReviews"),
                "availability": product.get("availabilityType"), "page": page,
                "position": (page - 1) * len(items) + position, "total_count": total,
                "source_url": response.url, "source": "samsclub_next_data_bootstrap",
                "raw": product, "timestamp": self.get_timestamp().isoformat(),
            }
        page_size = int(self._get(data, ("props", "pageProps", "initialSearchQueryVariables", "ps"), 45))
        if items and total and page * page_size < int(total) and page < self.max_pages:
            yield self._request(response.meta["category_url"], response.meta["category"], response.meta["category_name"], page + 1)
