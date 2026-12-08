from __future__ import annotations

import json
import re
import uuid
from urllib.parse import urljoin, urlsplit

import scrapy

from common.spiders.base_listing_spider import BaseListingSpider
from common.spiders.temu_categories import TEMU_CATEGORIES


class TemuListingSpider(BaseListingSpider):
    """Temu category listings from the first-party search_activation API."""

    name = "temu_listing"
    allowed_domains = ["temu.com", "www.temu.com"]
    categories = TEMU_CATEGORIES

    custom_settings = {
        "CONCURRENT_REQUESTS_PER_DOMAIN": 1,
        "DOWNLOAD_DELAY": 1,
        "FEED_EXPORT_FIELDS": [
            "category", "category_id", "item_id", "title", "url", "image_url",
            "price", "original_price", "currency", "position", "page", "source", "timestamp",
        ],
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not self.category:
            raise ValueError("Provide -a category=<name> from TEMU_CATEGORIES")
        self._entry = self.category_entry(self.category)
        if not self._entry and not (self.url or self.category_url):
            raise ValueError(f"Unknown category {self.category!r}")
        target = self.url or self.category_url or self._entry["url"]
        self._category_id = re.search(r"-o3-(\d+)", target).group(1)
        self._label = self.category
        self._list_id = uuid.uuid4().hex
        self._seen = set()

    def start_requests(self):
        target = self.url or self.category_url or self._entry["url"]
        yield scrapy.Request(target, callback=self.parse_category, headers=self._headers(), meta={"handle_httpstatus_all": True})

    def parse_category(self, response):
        # Establish the storefront cookie/session before requesting the XHR listing API.
        yield self._api_request(0, 1, response.url)

    def _api_request(self, offset, page, referer):
        payload = {
            "scene": "search_activation",
            "listId": self._list_id,
            "pageSn": 10012,
            "moduleCustomReqMap": {
                "200254": {"page_size": 50},
                "200256": {"pageSize": 50, "offset": offset, "opt_id": self._category_id},
            },
        }
        return scrapy.Request(
            "https://www.temu.com/api/poppy/v2/search_activation?scene=search_activation",
            method="POST", body=json.dumps(payload), callback=self.parse_api,
            headers={**self._headers(), "accept": "application/json, text/plain, */*", "content-type": "application/json;charset=UTF-8", "origin": "https://www.temu.com", "referer": referer},
            meta={"category": self._label, "page": page, "offset": offset, "referer": referer, "handle_httpstatus_all": True},
        )

    def parse_api(self, response):
        if response.status != 200:
            self.logger.error("Temu listing API returned HTTP %s", response.status)
            return
        try:
            payload = response.json()
        except Exception:
            self.logger.error("Temu listing API returned non-JSON: %s", response.text[:200])
            return
        if payload.get("error_code"):
            self.logger.error("Temu listing API error: %s", payload.get("error_msg"))
            return
        module = (payload.get("result") or payload).get("module_data") or (payload.get("result") or payload).get("moduleData") or {}
        listing = module.get("200256") or module.get(200256) or {}
        items = listing.get("goods_list") or listing.get("goodsList") or listing.get("goods") or listing.get("items") or []
        if isinstance(items, dict):
            items = items.get("goods_list") or items.get("items") or []
        if not items:
            self.logger.warning("Temu API response did not contain category product records")
            return
        emitted = 0
        for pos, product in enumerate(items, start=int(response.meta["offset"]) + 1):
            item_id = str(product.get("goods_id") or product.get("goodsId") or product.get("goodsIdStr") or product.get("product_id") or "")
            title = product.get("goods_name") or product.get("goodsName") or product.get("title")
            if not item_id or item_id in self._seen or not title:
                continue
            self._seen.add(item_id); emitted += 1
            image = product.get("goods_thumbnail_url") or product.get("goodsThumbnailUrl") or product.get("thumb_url") or product.get("image_url")
            price = product.get("price") or product.get("min_price") or product.get("minPrice")
            if isinstance(price, dict): price = price.get("price") or price.get("amount")
            yield {
                "category": response.meta["category"], "category_id": self._category_id,
                "item_id": item_id, "title": title,
                "url": urljoin("https://www.temu.com/", product.get("link_url") or product.get("linkUrl") or product.get("goods_url") or ""),
                "image_url": image, "price": self._number(price),
                "original_price": self._number(product.get("market_price") or product.get("marketPrice")),
                "currency": product.get("currency") or "USD", "position": pos,
                "page": response.meta["page"], "source": "temu_search_activation_api",
                "timestamp": self.get_timestamp().isoformat(),
            }
        has_more = listing.get("has_more") or listing.get("hasMore")
        if emitted and response.meta["page"] < self.max_pages and (has_more or len(items) >= 50):
            yield self._api_request(int(response.meta["offset"]) + len(items), int(response.meta["page"]) + 1, response.meta["referer"])

    @staticmethod
    def _number(value):
        if value in (None, ""):
            return None
        if isinstance(value, (int, float)):
            return value / 100 if value > 1000 else value
        match = re.search(r"\d+(?:\.\d+)?", str(value).replace(",", ""))
        return float(match.group()) if match else None

    @staticmethod
    def _headers():
        return {"user-agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36", "accept-language": "en-US,en;q=0.9"}
