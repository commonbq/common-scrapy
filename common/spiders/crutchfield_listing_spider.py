from __future__ import annotations

"""Crutchfield product listings from its page bootstrap and first-party list API."""

import json
import re
from urllib.parse import urlencode

import scrapy

from common.spiders.base_listing_spider import BaseListingSpider
from common.spiders.crutchfield_categories import CRUTCHFIELD_CATEGORIES


class CrutchfieldListingSpider(BaseListingSpider):
    name = "crutchfield_listing"
    allowed_domains = ["crutchfield.com", "www.crutchfield.com", "crutchfieldonline.com"]
    categories = CRUTCHFIELD_CATEGORIES

    custom_settings = {
        "HTTPERROR_ALLOW_ALL": True,
        "DOWNLOAD_DELAY": 0.5,
        "FEED_EXPORT_FIELDS": [
            "category", "item_id", "title", "subtitle", "brand", "price",
            "currency", "url", "image_url", "availability", "rating",
            "review_count", "position", "page", "listing_url", "raw",
            "timestamp",
        ],
    }

    def start_requests(self):
        url = self.url or self.category_url
        if not url:
            entry = self.category_entry(self.category)
            if not entry:
                raise ValueError(
                    f"Unknown category {self.category!r}; use one of: "
                    f"{', '.join(self.available_categories())}"
                )
            url = entry["url"]
            self.category_url = url
        yield scrapy.Request(url, callback=self.parse_bootstrap, meta={"page": 1})

    def parse_bootstrap(self, response):
        if response.status >= 400:
            raise RuntimeError(f"Crutchfield returned HTTP {response.status}: {response.url}")
        # The site's Vue product-list application bootstraps all first-page
        # records in newGlobals.Modules.ProductList.InitialProducts.
        match = re.search(r"var\s+newGlobals\s*=\s*(\{.*?\});", response.text, re.S)
        if not match:
            raise RuntimeError(f"Crutchfield ProductList bootstrap missing on {response.url}")
        try:
            globals_data = json.loads(match.group(1))
            module = globals_data["Modules"]["ProductList"]
            listing = module["InitialProducts"]
        except (KeyError, json.JSONDecodeError, TypeError) as exc:
            raise RuntimeError(f"Invalid Crutchfield ProductList bootstrap on {response.url}") from exc
        products = listing.get("Products") or []
        if not products:
            raise RuntimeError(f"Crutchfield bootstrap contained no products: {response.url}")
        yield from self._items(products, page=1, listing_url=response.url)

        if self.max_pages > 1:
            link = module.get("ListLink") or {}
            handler = link.get("HandlerLink")
            group_id = link.get("GroupId")
            if not handler or not group_id:
                raise RuntimeError("Crutchfield bootstrap lacks ProductList API handler/group")
            for page in range(2, self.max_pages + 1):
                url = f"{handler}?{urlencode({'g': group_id, 'pg': page, 'IncludeFilters': 'true'})}"
                yield scrapy.Request(
                    url,
                    callback=self.parse_api,
                    headers={"Accept": "application/json", "Referer": response.url},
                    meta={"page": page, "listing_url": response.url},
                )

    def parse_api(self, response):
        if response.status >= 400:
            raise RuntimeError(f"Crutchfield product API returned HTTP {response.status}: {response.url}")
        try:
            payload = json.loads(response.text)
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"Crutchfield product API returned invalid JSON: {response.url}") from exc
        products = payload.get("Products") or []
        if not products:
            raise RuntimeError(f"Crutchfield product API returned no products: {response.url}")
        yield from self._items(
            products,
            page=int(response.meta["page"]),
            listing_url=response.meta["listing_url"],
        )

    def _items(self, products, *, page: int, listing_url: str):
        for position, product in enumerate(products, start=1):
            price_html = product.get("PriceHtml") or product.get("DisplayPrice") or ""
            price_match = re.search(r"class=[\"']price[\"'][^>]*>\s*\$?([\d,]+(?:\.\d{2})?)", price_html)
            primary = product.get("SelectedOption") or {}
            image = product.get("PrimaryPhotoUrl") or primary.get("PrimaryPhotoUrl") or product.get("DefaultPhoto")
            url = primary.get("Url") or product.get("url") or product.get("Url")
            item_id = product.get("ItemNo") or primary.get("ItemNo") or product.get("Id")
            yield {
                "category": self.category,
                "item_id": str(item_id) if item_id is not None else None,
                "title": product.get("Title") or primary.get("Title"),
                "subtitle": product.get("SubTitle") or primary.get("SubTitle"),
                "brand": product.get("VendorName") or product.get("VendorMfr"),
                "price": float(price_match.group(1).replace(",", "")) if price_match else None,
                "currency": "USD",
                "url": url,
                "image_url": listing_url.split("/", 3)[0] + "//www.crutchfield.com" + image if image and image.startswith("/") else image,
                "availability": (product.get("StockStatusDetail") or {}).get("StockLevelText"),
                "rating": product.get("AverageRating"),
                "review_count": product.get("RatingCount"),
                "position": position,
                "page": page,
                "listing_url": listing_url,
                "raw": product,
                "timestamp": self.get_timestamp(),
            }
