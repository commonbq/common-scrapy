"""Naver Fashion Town listings from its first-party GraphQL product API."""

from __future__ import annotations

import json
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import scrapy
from dotenv import dotenv_values

from common.spiders.base_listing_spider import BaseListingSpider
from common.spiders.naver_fashion_categories import NAVER_FASHION_CATEGORIES

API_URL = "https://veco-api.shopping.naver.com/api/v2/graphql"
PRODUCTS_QUERY = """query getPagedProducts($params: ProductParams!) {
  pagedProducts(params: $params) {
    hasMore page cursor { value type }
    products { page product {
      id name originalProductNo salePrice pcDiscountedSalePrice pcDiscountedRatio
      soldout totalReviewCount averageReviewScore productCategoryId productCategoryName
      nvMid brand { id name } images { imageUrl representativeImage }
      channel { id name channelUid accountId }
    } }
  }
}"""


class NaverListingSpider(BaseListingSpider):
    name = "naver_listing"
    allowed_domains = ["shopping.naver.com", "veco-api.shopping.naver.com"]
    categories = NAVER_FASHION_CATEGORIES
    custom_settings = {
        "CONCURRENT_REQUESTS_PER_DOMAIN": 1,
        "DOWNLOAD_DELAY": 0.5,
        "FEED_EXPORT_FIELDS": [
            "category", "department", "category_id", "item_id", "title", "url",
            "price", "original_price", "discount_percent", "currency", "image_url",
            "brand", "category_name", "sold_out", "review_count", "rating",
            "page", "position", "source_url", "source", "raw",
        ],
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        proxy = dotenv_values(".env").get("SCRAPEOPS_PROXY")
        if not proxy:
            raise ValueError("SCRAPEOPS_PROXY must be configured in .env")
        parts = urlsplit(proxy)
        query = dict(parse_qsl(parts.query, keep_blank_values=True))
        query.setdefault("country", "kr")
        self.proxy = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))
        self._seen: set[str] = set()

    async def start(self):
        entry = self.category_entry(self.category)
        target = self.url or self.category_url or (entry.get("url") if entry else None)
        if not target:
            raise ValueError(f"Unknown Naver Fashion Town category {self.category!r}; choose one of {self.available_categories()}")
        if not isinstance(entry, dict):
            entry = {"url": target, "category": self.category or "custom", "group": "custom"}
        yield scrapy.Request(
            target, callback=self.parse_bootstrap, errback=self._request_failed,
            meta={"proxy": self.proxy, "entry": entry},
            headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                     "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8"},
        )

    def parse_bootstrap(self, response):
        if response.status != 200 or "__NEXT_DATA__" not in response.text:
            raise RuntimeError(f"Naver Fashion Town category bootstrap unavailable (HTTP {response.status})")
        entry = response.meta["entry"]
        category_id = response.url.rstrip("/").rsplit("/", 1)[-1]
        if not category_id.isdigit():
            raise RuntimeError(f"Could not identify Naver display category from {response.url}")
        yield self._api_request(entry, category_id, 1, response.url)

    def _api_request(self, entry, category_id, page, referer):
        params = {
            "displayCategoryId": category_id, "page": page, "pageSize": 30,
            "useNonSubVertical": True, "filterSoldOut": True,
        }
        body = {"operationName": "getPagedProducts", "variables": {"params": params}, "query": PRODUCTS_QUERY}
        return scrapy.Request(
            API_URL, method="POST", body=json.dumps(body), callback=self.parse_api,
            errback=self._request_failed, dont_filter=True,
            headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                     "Accept": "application/json, text/plain, */*", "Content-Type": "application/json",
                     "Origin": "https://shopping.naver.com", "Referer": referer},
            meta={"proxy": self.proxy, "entry": entry, "category_id": category_id,
                  "page": page, "referer": referer},
        )

    def parse_api(self, response):
        if response.status != 200:
            raise RuntimeError(f"Naver Fashion Town GraphQL returned HTTP {response.status}: {response.text[:300]}")
        try:
            result = response.json().get("data", {}).get("pagedProducts", {})
            rows = result.get("products", [])
        except (ValueError, AttributeError) as exc:
            raise RuntimeError(f"Naver Fashion Town GraphQL returned invalid JSON: {response.text[:300]}") from exc
        if not rows:
            raise RuntimeError(f"Naver Fashion Town GraphQL returned no products for display category {response.meta['category_id']}: {response.text[:300]}")
        entry, page = response.meta["entry"], response.meta["page"]
        for position, row in enumerate(rows, 1):
            product = row.get("product") or {}
            item_id = str(product.get("originalProductNo") or product.get("id") or "")
            if not item_id or item_id in self._seen:
                continue
            self._seen.add(item_id)
            images = product.get("images") or []
            image = next((im.get("imageUrl") for im in images if im.get("imageUrl")), None)
            price = product.get("pcDiscountedSalePrice") or product.get("salePrice")
            yield {
                "category": entry.get("category"), "department": entry.get("group"),
                "category_id": response.meta["category_id"], "item_id": item_id,
                "title": product.get("name"),
                "url": f"https://shopping.naver.com/window/fashion-group/products/{product.get('nvMid') or item_id}",
                "price": price, "original_price": product.get("salePrice"),
                "discount_percent": product.get("pcDiscountedRatio"), "currency": "KRW",
                "image_url": image, "brand": (product.get("brand") or {}).get("name"),
                "category_name": product.get("productCategoryName"),
                "sold_out": product.get("soldout"), "review_count": product.get("totalReviewCount"),
                "rating": product.get("averageReviewScore"), "page": page,
                "position": position, "source_url": response.url,
                "source": "naver_veco_paged_products", "raw": product,
            }
        if result.get("hasMore") and page < self.max_pages:
            yield self._api_request(entry, response.meta["category_id"], page + 1, response.meta["referer"])

    def _request_failed(self, failure):
        raise RuntimeError(f"Naver Fashion Town request failed: {failure.value}")
