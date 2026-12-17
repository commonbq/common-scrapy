from __future__ import annotations

import json
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

import scrapy

from common.spiders.base_listing_spider import BaseListingSpider
from common.spiders.athleta_categories import ATHLETA_CATEGORIES
from common.spiders.retail_bootstrap_utils import extract_next_flight_rows


class AthletaListingSpider(BaseListingSpider):
    """Athleta US catalog from its React Flight/commerce bootstrap state."""

    name = "athleta_listing"
    allowed_domains = ["athleta.gap.com"]
    categories = ATHLETA_CATEGORIES
    page_limit = 3

    custom_settings = {
        "HTTPERROR_ALLOW_ALL": True,
        "DOWNLOAD_DELAY": 0.5,
        "FEED_EXPORT_FIELDS": [
            "category", "subcategory", "item_id", "style_id", "title", "brand",
            "url", "image_url", "color", "price", "original_price", "currency",
            "availability", "rating", "reviews_count", "page", "source", "raw",
            "timestamp",
        ],
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._seen: set[str] = set()

    def start_requests(self):
        selected = self.category_targets(self.category)
        if selected is None:
            raise ValueError(
                f"Unknown category {self.category!r}. Available categories: "
                f"{', '.join(self.available_categories())}"
            )
        self._seen.clear()
        for subcategory, listing_url in selected.items():
            if self.url or self.category_url:
                listing_url = self.resolve_target_url()
            yield self._request(listing_url, subcategory, 1)

    def _request(self, listing_url: str, subcategory: str, page: int):
        parsed = urlparse(listing_url)
        query = parse_qs(parsed.query, keep_blank_values=True)
        if page > 1:
            # The storefront's pagination state is zero-based: initial state
            # reports currentPage=0 for the first page.
            query["pageNumber"] = [str(page - 1)]
        url = urlunparse(parsed._replace(query=urlencode(query, doseq=True)))
        return scrapy.Request(
            url,
            callback=self.parse,
            headers={"Accept": "text/html", "Referer": "https://athleta.gap.com/"},
            meta={"listing_url": listing_url, "subcategory": subcategory, "page": page},
        )

    @staticmethod
    def _balanced_object(text: str, start: int) -> str | None:
        depth = 0
        quoted = escaped = False
        for index in range(start, len(text)):
            char = text[index]
            if quoted:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == '"':
                    quoted = False
            elif char == '"':
                quoted = True
            elif char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    return text[start : index + 1]
        return None

    @classmethod
    def _initial_data(cls, response) -> dict | None:
        for row in extract_next_flight_rows(response.text):
            marker = '"fullPsInitialData":'
            position = row.find(marker)
            if position < 0:
                continue
            start = row.find("{", position + len(marker))
            blob = cls._balanced_object(row, start)
            if blob:
                try:
                    return json.loads(blob)
                except json.JSONDecodeError:
                    continue
        return None

    def parse(self, response):
        if response.status != 200 or len(response.body) < 1000:
            raise RuntimeError(f"Athleta catalog page unavailable: HTTP {response.status} {response.url}")
        data = self._initial_data(response)
        if not data or not isinstance(data.get("products"), list):
            raise RuntimeError(f"Athleta bootstrap catalog data missing: {response.url}")
        products = data["products"]
        page = int(response.meta["page"])
        current_page = int((data.get("pagination") or {}).get("currentPage") or 0)
        if current_page != page - 1:
            raise RuntimeError(
                f"Athleta bootstrap returned page {current_page + 1} when page {page} "
                f"was requested: {response.url}"
            )
        if not products and page == 1:
            raise RuntimeError(f"Athleta bootstrap returned no products: {response.url}")

        for product in products:
            if not isinstance(product, dict):
                continue
            for color in product.get("styleColors") or []:
                if not isinstance(color, dict):
                    continue
                item_id = str(color.get("ccId") or product.get("styleId") or "")
                if not item_id or item_id in self._seen:
                    continue
                self._seen.add(item_id)
                images = color.get("images") or []
                image = next((i.get("path") for i in images if i.get("type") == "P01"), None)
                price = self._number(color.get("effectivePrice"))
                yield {
                    "category": self.category,
                    "subcategory": response.meta["subcategory"],
                    "item_id": item_id,
                    "style_id": str(product.get("styleId") or "") or None,
                    "title": product.get("styleName"),
                    "brand": "Athleta",
                    "url": f"https://athleta.gap.com/browse/product.do?pid={item_id}",
                    "image_url": f"https://athleta.gap.com{image}" if image else None,
                    "color": color.get("ccShortDescription") or color.get("ccName"),
                    "price": price,
                    "original_price": self._number(color.get("regularPrice")),
                    "currency": "USD" if price is not None else None,
                    "availability": color.get("inventoryStatus"),
                    "rating": self._number(product.get("reviewScore")),
                    "reviews_count": product.get("reviewCount"),
                    "page": page,
                    "source": "athleta_react_flight_bootstrap",
                    "raw": {"product": product, "color": color},
                }

        pagination = data.get("pagination") or {}
        total = min(self.max_pages, self.page_limit, int(pagination.get("pageNumberTotal") or 1))
        if page < total:
            yield self._request(response.meta["listing_url"], response.meta["subcategory"], page + 1)

    @staticmethod
    def _number(value):
        try:
            return float(value) if value is not None else None
        except (TypeError, ValueError):
            return None
