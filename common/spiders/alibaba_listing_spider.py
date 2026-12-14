from __future__ import annotations

import json
import re
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import scrapy

from common.spiders.alibaba_categories import ALIBABA_CATEGORIES
from common.spiders.base_listing_spider import BaseListingSpider


class AlibabaListingSpider(BaseListingSpider):
    """Alibaba product listings from the storefront's proTextSearch API only."""

    name = "alibaba_listing"
    allowed_domains = ["alibaba.com"]
    categories = ALIBABA_CATEGORIES

    custom_settings = {
        "HTTPERROR_ALLOW_ALL": True,
        "FEED_EXPORT_FIELDS": [
            "item_id", "title", "url", "supplier", "price", "price_min",
            "price_max", "currency", "moq", "image_url", "category",
            "category_url", "page", "position", "source", "raw", "timestamp",
        ],
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._seen_ids: set[str] = set()

    def start_requests(self):
        if not self.category:
            raise ValueError("Provide -a category=<one of the Alibaba category slugs>")
        entry = self.category_entry(self.category)
        if not entry:
            raise ValueError(f"Unknown Alibaba category {self.category!r}")
        target = entry["url"]
        yield scrapy.Request(
            target,
            callback=self.parse_search_page,
            headers=self._headers(target),
            meta={"category": self.category, "category_url": target, "page": 1},
        )

    @staticmethod
    def _headers(referer: str) -> dict[str, str]:
        return {
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
            "Accept": "application/json, text/plain, */*",
            "Referer": referer,
        }

    def parse_search_page(self, response: scrapy.http.Response):
        if response.status != 200 or "_____tmd_____" in response.text:
            raise RuntimeError(f"Alibaba search page blocked (HTTP {response.status}): {response.url}")
        match = re.search(r'__icbu_search_intention_id\s*=\s*["\']([^"\']+)', response.text)
        if not match:
            raise RuntimeError(f"Alibaba search intention ID missing from category page: {response.url}")
        yield self._api_request(response.meta["category_url"], match.group(1), 1, response.meta)

    def _api_request(self, category_url: str, intention_id: str, page: int, meta: dict):
        parsed = urlparse(category_url)
        params = dict(parse_qsl(parsed.query, keep_blank_values=True))
        params.update({
            "newPro": "true", "page": str(page), "pageSize": "60",
            "from": "tradeSearch", "intentionId": intention_id,
        })
        api_url = urlunparse(("https", "www.alibaba.com", "/search/api/proTextSearch", "", urlencode(params), ""))
        return scrapy.Request(
            api_url, callback=self.parse_api, headers=self._headers(category_url),
            meta={**meta, "intention_id": intention_id, "page": page},
        )

    def parse_api(self, response: scrapy.http.Response):
        if response.status != 200:
            raise RuntimeError(f"Alibaba product API returned HTTP {response.status}: {response.url}")
        try:
            payload = json.loads(response.text)
        except (TypeError, ValueError) as exc:
            raise RuntimeError(f"Alibaba product API returned non-JSON data: {response.url}") from exc
        model = payload.get("model") if isinstance(payload, dict) else None
        if not isinstance(model, dict) or payload.get("success") is False:
            code = payload.get("msgCode") if isinstance(payload, dict) else None
            raise RuntimeError(f"Alibaba proTextSearch API returned no product model ({code or 'invalid response'}): {response.url}")

        offers = self._offers(model)
        if not offers:
            raise RuntimeError(f"Alibaba proTextSearch returned no offers on page {response.meta['page']}: {response.url}")
        for position, offer in enumerate(offers, start=1):
            if not isinstance(offer, dict):
                continue
            item_id = self._first(offer, "productId", "productID", "offerId", "id", "itemId")
            title = self._first(offer, "subject", "title", "productTitle", "name")
            product_url = self._first(offer, "productUrl", "detailUrl", "url", "productURL")
            if not item_id and not product_url:
                continue
            dedupe = str(item_id or product_url)
            if dedupe in self._seen_ids:
                continue
            self._seen_ids.add(dedupe)
            price = offer.get("price") if isinstance(offer.get("price"), dict) else {}
            image = self._first(offer, "imageUrl", "image", "imageURL", "productImage")
            if isinstance(image, dict):
                image = self._first(image, "url", "imageUrl", "src")
            yield {
                "item_id": str(item_id) if item_id is not None else None,
                "title": title,
                "url": response.urljoin(product_url) if product_url else None,
                "supplier": self._first(offer, "companyName", "supplierName", "supplier", "company"),
                "price": self._first(price, "formattedPrice", "price", "value") or self._first(offer, "price", "priceDisplay"),
                "price_min": self._first(offer, "priceMin", "minPrice"),
                "price_max": self._first(offer, "priceMax", "maxPrice"),
                "currency": self._first(price, "currency", "currencyCode") or self._first(offer, "currency", "currencyCode"),
                "moq": self._first(offer, "minOrder", "minOrderQuantity", "moq"),
                "image_url": response.urljoin(image) if isinstance(image, str) and image.startswith("/") else image,
                "category": response.meta["category"],
                "category_url": response.meta["category_url"],
                "page": response.meta["page"], "position": position,
                "source": "proTextSearch_api", "raw": offer,
            }

        pagination = model.get("paginationData") or model.get("pagination") or {}
        total_pages = pagination.get("totalPage") or pagination.get("totalPages") or model.get("totalPage")
        page = int(response.meta["page"])
        if page < self.max_pages and total_pages and page < int(total_pages):
            yield self._api_request(
                response.meta["category_url"], response.meta["intention_id"],
                page + 1, response.meta,
            )

    @classmethod
    def _offers(cls, model: dict):
        for key in ("offers", "offerList", "productList", "products", "items"):
            value = model.get(key)
            if isinstance(value, list):
                return value
        result = model.get("searchResult") or model.get("result")
        if isinstance(result, dict):
            return cls._offers(result)
        return []

    @staticmethod
    def _first(data: dict, *keys):
        return next((data.get(key) for key in keys if data.get(key) not in (None, "")), None)
