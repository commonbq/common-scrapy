from __future__ import annotations

import json
import re
from urllib.parse import urlencode, urlsplit

import scrapy

from common.spiders.base_listing_spider import BaseListingSpider
from common.spiders.dsw_categories import DSW_CATEGORIES


class DswListingSpider(BaseListingSpider):
    """DSW product listings from the storefront's Reflektion page API.

    DSW's Angular category pages are an empty application shell. The single
    product source is the v3 page API used by the storefront; the category URI
    provides its taxonomy context and API page numbers provide pagination.
    """

    name = "dsw_listing"
    allowed_domains = ["dsw.com", "www.dsw.com", "api.dsw.com"]
    categories = DSW_CATEGORIES
    require_category_arg = False
    API = "https://api.dsw.com/content/api/v3/page"
    PAGE_SIZE = 48

    custom_settings = {
        "HTTPERROR_ALLOW_ALL": True,
        "CONCURRENT_REQUESTS_PER_DOMAIN": 1,
        "DOWNLOAD_DELAY": 0.5,
        "FEED_EXPORT_FIELDS": [
            "category", "category_url", "page", "position", "item_id",
            "title", "brand", "url", "image_url", "price", "original_price",
            "currency", "availability", "rating", "reviews_count", "source", "raw",
        ],
    }
    headers = {
        "accept": "application/json, text/plain, */*",
        "content-type": "application/json",
        "origin": "https://www.dsw.com",
        "referer": "https://www.dsw.com/",
        "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36",
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not (self.category or self.category_url or self.url):
            raise ValueError("Provide category, category_url, or url")
        self._seen: set[str] = set()

    def start_requests(self):
        yield self._api_request(self.resolve_target_url(), 1)

    def _api_request(self, category_url: str, page: int):
        uri = urlsplit(category_url).path or "/category"
        query = urlencode({"rfk_account": "dswus_prod", "banner": "dswus", "uri": uri})
        body = {
            "widgets": [{
                "id": "list_products", "type": "search",
                "parameters": {"copy_format": "json"},
                "content": {"products": {"page_size": self.PAGE_SIZE, "page_number": page}},
            }],
            "context": {
                "user": {"rfk_uuid": ""},
                "device": {"app_type": "browser", "device_type": "desktop", "app_version": ""},
                "page": {"referrer": ""}, "campaign": {}, "ads": {},
            },
            "content": {"products": {"page_size": self.PAGE_SIZE, "page_number": page}},
            "query": {}, "filter": {},
        }
        return scrapy.Request(
            f"{self.API}?{query}", method="POST", body=json.dumps(body),
            headers=self.headers, callback=self.parse_api,
            meta={"category_url": category_url, "page": page, "uri": uri},
            dont_filter=True,
        )

    @staticmethod
    def _dicts(value):
        if isinstance(value, dict):
            yield value
            for child in value.values():
                yield from DswListingSpider._dicts(child)
        elif isinstance(value, list):
            for child in value:
                yield from DswListingSpider._dicts(child)

    @staticmethod
    def _first(record, *keys):
        for key in keys:
            value = record.get(key)
            if value not in (None, "", [], {}):
                return value
        return None

    @staticmethod
    def _text(value):
        if isinstance(value, dict):
            return value.get("value") or value.get("amount") or value.get("formatted")
        return value

    def parse_api(self, response):
        if response.status != 200:
            raise RuntimeError(f"DSW page API returned HTTP {response.status}: {response.url}")
        try:
            payload = response.json()
        except (json.JSONDecodeError, ValueError) as exc:
            raise RuntimeError(f"DSW page API returned invalid JSON: {response.url}") from exc
        if payload.get("errors"):
            details = "; ".join(error.get("message", "API error") for error in payload["errors"])
            raise RuntimeError(f"DSW page API rejected the request: {details}")
        products = []
        seen_records = set()
        for record in self._dicts(payload):
            title = self._first(record, "title", "name", "product_name")
            item_id = self._first(record, "item_code", "itemCode", "product_id", "productId", "sku", "id")
            if not title or not item_id or not any(k in record for k in ("price", "price_min", "clearance_price", "url", "image", "images")):
                continue
            key = str(item_id)
            if key not in seen_records:
                seen_records.add(key)
                products.append(record)
        if not products:
            raise RuntimeError(f"DSW page API had no product records: {response.url}")

        page = int(response.meta["page"])
        category_url = response.meta["category_url"]
        emitted = 0
        for position, record in enumerate(products, 1):
            item_id = str(self._first(record, "item_code", "itemCode", "product_id", "productId", "sku", "id"))
            if item_id in self._seen:
                continue
            self._seen.add(item_id)
            price = self._text(self._first(record, "clearance_price", "price", "price_min", "sale_price", "current_price"))
            original_price = self._text(self._first(record, "msrp_list", "original_price", "list_price", "regular_price"))
            image = self._first(record, "image", "image_url", "primary_image", "images")
            if isinstance(image, list):
                image = image[0] if image else None
            elif isinstance(image, dict):
                image = self._first(image, "url", "src", "href")
            url = self._first(record, "url", "product_url", "pdp_url")
            if isinstance(url, str) and url.startswith("/"):
                url = response.urljoin(url)
            raw = dict(record)
            raw["_category_uri"] = response.meta["uri"]
            yield {
                "category": self.category or response.meta["uri"].rsplit("/", 1)[-1] or "category",
                "category_url": category_url, "page": page, "position": position,
                "item_id": item_id, "title": self._text(self._first(record, "title", "name", "product_name")),
                "brand": self._text(self._first(record, "brand", "brand_name")),
                "url": url, "image_url": image, "price": price, "original_price": original_price,
                "currency": self._first(record, "currency", "price_currency") or "USD",
                "availability": self._first(record, "availability", "inventory_status", "stock_status"),
                "rating": self._first(record, "review_rating", "rating", "average_rating"),
                "reviews_count": self._first(record, "review_count", "reviews_count"),
                "source": "dsw_reflektion_page_api", "raw": raw,
            }
            emitted += 1

        if emitted and page < self.max_pages:
            yield self._api_request(category_url, page + 1)
