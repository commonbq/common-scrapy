from __future__ import annotations

"""AliExpress listings from the page's ``_dida_config_`` bootstrap state only."""

import json
import re
from typing import Any
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

import scrapy

from common.spiders.base_listing_spider import BaseListingSpider
from common.spiders.aliexpress_categories import ALIEXPRESS_CATEGORIES


class AliexpressListingSpider(BaseListingSpider):
    name = "aliexpress_listing"
    allowed_domains = ["aliexpress.com", "www.aliexpress.com", "aliexpress.us"]
    categories = ALIEXPRESS_CATEGORIES
    require_category_arg = False
    STATE_RE = re.compile(r"window\._dida_config_\._init_data_\s*=\s*\{\s*data:\s*")
    PRODUCT_RE = re.compile(r'"productId"\s*:\s*"?(\d+)"?')
    custom_settings = {
        "HTTPERROR_ALLOW_ALL": True,
        "FEED_EXPORT_FIELDS": ["category", "item_id", "title", "url", "image_url", "price", "original_price", "currency", "rating", "orders", "page", "position", "category_url", "source", "raw", "timestamp"],
    }

    def start_requests(self):
        entry = self.category_entry(self.category) if self.category else self.category_entry("beauty-health")
        self._category = entry["category"]
        url = self.url or self.category_url or entry["url"]
        yield scrapy.Request(url, callback=self.parse, meta={"page": 1, "category_url": url}, headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36", "Accept-Language": "en-US,en;q=0.9"})

    def parse(self, response):
        match = self.STATE_RE.search(response.text)
        if not match:
            raise RuntimeError(f"AliExpress did not return _dida_config_ bootstrap state: {response.url}")
        # The site's state is JavaScript object notation (unquoted object keys), so
        # isolate each authoritative product record and read quoted scalar fields.
        text = response.text[match.end():]
        ids = list(self.PRODUCT_RE.finditer(text))
        if not ids:
            raise RuntimeError(f"AliExpress bootstrap contained no productId records: {response.url}")
        page = int(response.meta["page"])
        category_url = response.meta["category_url"]
        for position, item_match in enumerate(ids, 1):
            start = max(0, item_match.start() - 1200)
            end = min(len(text), item_match.end() + 2600)
            snippet = text[start:end]
            item_id = item_match.group(1)
            def val(pattern):
                m = re.search(pattern, snippet)
                return m.group(1).strip() if m else None
            title = val(r'"displayTitle"\s*:\s*"((?:\\.|[^"\\])*)"')
            image = val(r'"imgUrl"\s*:\s*"((?:\\.|[^"\\])*)"')
            price = val(r'"salePrice"\s*:\s*\{[^{}]*?"minPrice"\s*:\s*([\d.]+)')
            original = val(r'"originalPrice"\s*:\s*\{[^{}]*?"minPrice"\s*:\s*([\d.]+)')
            if title:
                title = json.loads('"' + title + '"')
            if image and image.startswith("//"):
                image = "https:" + image
            yield {"category": self._category, "item_id": item_id, "title": title, "url": f"https://www.aliexpress.com/item/{item_id}.html", "image_url": image, "price": float(price) if price else None, "original_price": float(original) if original else None, "currency": "USD", "rating": None, "orders": None, "page": page, "position": position, "category_url": category_url, "source": "bootstrap", "raw": {"product_id": item_id}, "timestamp": self.job_timestamp.isoformat()}
        if page < self.max_pages:
            parts = urlsplit(response.url)
            query = dict(parse_qsl(parts.query, keep_blank_values=True))
            query["page"] = str(page + 1)
            yield scrapy.Request(urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment)), callback=self.parse, meta={**response.meta, "page": page + 1}, dont_filter=True, headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36", "Accept-Language": "en-US,en;q=0.9"})
