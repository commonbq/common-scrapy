from __future__ import annotations

import json
import re
from urllib.parse import urljoin

import scrapy

from common.spiders.base_listing_spider import BaseListingSpider
from common.spiders.google_play_categories import GOOGLE_PLAY_CATEGORIES


class GooglePlayListingSpider(BaseListingSpider):
    """Google Play app listings extracted exclusively from AF_initDataCallback hydration."""

    name = "google_play_listing"
    allowed_domains = ["play.google.com"]
    categories = GOOGLE_PLAY_CATEGORIES
    custom_settings = {
        "FEED_EXPORT_FIELDS": ["category", "item_id", "title", "url", "rating", "reviews_count", "price", "currency", "image_url", "position", "source", "raw", "timestamp"],
        "DOWNLOAD_DELAY": 0.5,
    }
    package_re = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z0-9_]+)+$")

    def start_requests(self):
        selected = self.category_targets(self.category)
        if selected is None:
            raise ValueError(f"Unknown category {self.category!r}; available: {', '.join(self.available_categories())}")
        for category, url in selected.items():
            yield scrapy.Request(url, callback=self.parse, meta={"category": category})

    def parse(self, response):
        # Google Play serializes category page models in AF_initDataCallback data arrays.
        rows = []
        seen = set()
        for data in self._hydrated_data(response.text):
            for row in self._app_records(data):
                package_id = row.get("package")
                if not package_id or package_id in seen:
                    continue
                seen.add(package_id)
                rows.append(row)
        if not rows:
            raise RuntimeError(f"No app records found in Google Play hydration data: {response.url}")
        for position, row in enumerate(rows, 1):
            yield {
                "category": response.meta["category"], "item_id": row["package"],
                "title": row.get("title"),
                "url": f"https://play.google.com/store/apps/details?id={row['package']}&hl=en_US&gl=US",
                "rating": row.get("rating"), "reviews_count": row.get("reviews_count"),
                "price": 0.0, "currency": "USD", "image_url": row.get("image_url"),
                "position": position, "source": "google_play_af_init_data", "raw": row["raw"],
            }

    @staticmethod
    def _hydrated_data(html):
        for callback in re.finditer(r"AF_initDataCallback\(\{", html):
            marker = re.search(r"\bdata\s*:", html[callback.end():])
            if not marker:
                continue
            start = callback.end() + marker.end()
            while start < len(html) and html[start].isspace():
                start += 1
            if start >= len(html) or html[start] != "[":
                continue
            depth, in_string, escaped = 0, False, False
            for end in range(start, len(html)):
                char = html[end]
                if in_string:
                    if escaped:
                        escaped = False
                    elif char == "\\":
                        escaped = True
                    elif char == '"':
                        in_string = False
                elif char == '"':
                    in_string = True
                elif char == "[":
                    depth += 1
                elif char == "]":
                    depth -= 1
                    if depth == 0:
                        try:
                            yield json.loads(html[start:end + 1])
                        except ValueError:
                            pass
                        break

    @classmethod
    def _app_records(cls, node):
        if isinstance(node, list):
            for index, value in enumerate(node):
                if isinstance(value, str) and cls.package_re.match(value):
                    neighbors = node[max(0, index - 6):index + 7]
                    strings = [x for x in neighbors if isinstance(x, str)]
                    title = next((x for x in strings if x != value and len(x) > 2 and not x.startswith("http")), None)
                    image = next((x for x in strings if x.startswith("https://") and ("googleusercontent" in x or "gstatic" in x)), None)
                    numbers = [x for x in neighbors if isinstance(x, (float, int)) and not isinstance(x, bool)]
                    yield {"package": value, "title": title, "image_url": image, "rating": next((x for x in numbers if 0 <= x <= 5), None), "reviews_count": None, "raw": node}
                else:
                    yield from cls._app_records(value)
        elif isinstance(node, dict):
            if "packageName" in node or "appId" in node:
                package = node.get("packageName") or node.get("appId")
                if isinstance(package, str) and cls.package_re.match(package):
                    yield {"package": package, "title": node.get("title") or node.get("name"), "image_url": node.get("image") or node.get("icon"), "rating": node.get("rating"), "reviews_count": node.get("reviewsCount"), "raw": node}
            for value in node.values():
                yield from cls._app_records(value)
