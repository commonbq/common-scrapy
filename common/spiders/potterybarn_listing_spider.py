from __future__ import annotations

"""Pottery Barn listings from the Constructor search API (single data source)."""

import json
from urllib.parse import urlencode, urlsplit

import scrapy
from common.spiders.base_listing_spider import BaseListingSpider
from common.spiders.potterybarn_categories import POTTERYBARN_CATEGORIES


class PotterybarnListingSpider(BaseListingSpider):
    name = "potterybarn_listing"
    allowed_domains = ["potterybarn.com", "dxpapi.com"]
    categories = POTTERYBARN_CATEGORIES
    api_url = "https://core.dxpapi.com/api/v1/core/search/{}"
    page_size = 200

    custom_settings = {
        "CONCURRENT_REQUESTS_PER_DOMAIN": 1,
        "DOWNLOAD_DELAY": 0.5,
        "FEED_EXPORT_FIELDS": [
            "item_id", "title", "brand", "url", "image_url", "price",
            "original_price", "currency", "availability", "category",
            "page", "position", "total_count", "source", "timestamp", "raw",
        ],
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not (self.category or self.category_url or self.url):
            raise ValueError("Provide category, category_url, or url")
        self._seen: set[str] = set()
        self._api_key = None

    def start_requests(self):
        category_url = self.resolve_target_url()
        # The page's own initial-state bootstrap supplies Constructor's public API key.
        yield scrapy.Request(category_url, callback=self.parse_bootstrap, meta={"category_url": category_url})

    def parse_bootstrap(self, response):
        if response.status != 200:
            raise RuntimeError(f"Pottery Barn category page returned HTTP {response.status}: {response.url}")
        marker = "window.__INITIAL_STATE__="
        start = response.text.find(marker)
        if start < 0:
            raise RuntimeError("Pottery Barn response did not contain its initial-state bootstrap")
        start += len(marker)
        try:
            state, _ = json.JSONDecoder().raw_decode(response.text[start:])
        except ValueError as exc:
            raise RuntimeError("Pottery Barn initial-state bootstrap was invalid JSON") from exc
        shop = state.get("shop") or {}
        config = shop.get("searchEngineConfig") or {}
        account_id = str(config.get("thematicAccountId") or "")
        api_key = config.get("constructorKey")
        if not account_id or not api_key:
            raise RuntimeError("Pottery Barn bootstrap did not provide Constructor account/key")
        self._api_key = api_key
        category_id = str(shop.get("categoryId") or urlsplit(response.url).path.rstrip("/").split("/")[-1])
        yield self._api_request(response.meta["category_url"], category_id, account_id, 0, 1)

    def _api_request(self, category_url: str, category_id: str, account_id: str, offset: int, page: int):
        params = {
            "account_id": account_id,
            "key": self._api_key,
            "c": "ciojs-client-2.68.0",
            "offset": offset,
            "num_results_per_page": self.page_size,
            "section": "Products",
        }
        url = self.api_url.format(category_id) + "?" + urlencode(params)
        return scrapy.Request(
            url,
            headers={"Accept": "application/json", "Referer": category_url},
            callback=self.parse_api,
            meta={"category_url": category_url, "category_id": category_id,
                  "account_id": account_id, "offset": offset, "page": page},
            dont_filter=True,
        )

    def parse_api(self, response):
        if response.status != 200:
            raise RuntimeError(f"Constructor API returned HTTP {response.status}: {response.url}")
        try:
            payload = response.json()
        except ValueError as exc:
            raise RuntimeError("Constructor API returned invalid JSON") from exc
        results = (payload.get("response") or {}).get("results")
        if not isinstance(results, list) or not results:
            raise RuntimeError(f"Constructor API returned no products for {response.meta['category_id']}")
        page = int(response.meta["page"])
        offset = int(response.meta["offset"])
        response_data = payload["response"]
        total = response_data.get("numFound") or len(results)
        emitted = 0
        for position, result in enumerate(results, 1):
            product = result.get("data") or {}
            item_id = str(product.get("pid") or product.get("id") or "").strip()
            if not item_id or item_id in self._seen:
                continue
            self._seen.add(item_id)
            price = product.get("sale_price") or product.get("price") or product.get("lowestPrice")
            original = product.get("price") if product.get("sale_price") else None
            url = product.get("url")
            if url and url.startswith("/"):
                url = "https://www.potterybarn.com" + url
            emitted += 1
            yield {
                "item_id": item_id,
                "title": product.get("title") or result.get("value"),
                "brand": product.get("brand"),
                "url": url,
                "image_url": product.get("thumb_image") or product.get("image_url"),
                "price": price,
                "original_price": original,
                "currency": "USD",
                "availability": product.get("availability"),
                "category": self.category or "custom",
                "page": page,
                "position": offset + position,
                "total_count": total,
                "source": "potterybarn_constructor_api",
                "timestamp": self.get_timestamp(),
                "raw": result,
            }
        next_offset = offset + len(results)
        if emitted and next_offset < total and page < self.max_pages:
            yield self._api_request(response.meta["category_url"], response.meta["category_id"],
                                    response.meta["account_id"], next_offset, page + 1)
