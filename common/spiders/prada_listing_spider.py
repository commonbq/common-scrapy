from __future__ import annotations

"""Prada US listing spider using only the Nuxt server bootstrap state."""

import json
import re
from datetime import datetime
from typing import Any
from urllib.parse import urljoin

import scrapy

from common.spiders.base_listing_spider import BaseListingSpider
from common.spiders.prada_categories import PRADA_CATEGORIES

_NUXT_RE = re.compile(r'<script[^>]*id="__NUXT_DATA__"[^>]*>(.*?)</script>', re.S)


def _resolve(data: list[Any], value: Any, depth: int = 0, memo: dict[int, Any] | None = None, active: set[int] | None = None) -> Any:
    """Resolve Nuxt's devalue references without consulting rendered markup."""
    if depth > 40:
        return None
    memo = memo if memo is not None else {}
    active = active if active is not None else set()
    if isinstance(value, int) and not isinstance(value, bool):
        if value < 0 or value >= len(data):
            return None
        if value in memo:
            return memo[value]
        if value in active:
            return None
        active.add(value)
        result = _resolve(data, data[value], depth + 1, memo, active)
        active.remove(value)
        memo[value] = result
        return result
    if isinstance(value, list):
        if value and value[0] in {"ShallowReactive", "Reactive", "Ref", "ShallowRef"} and len(value) > 1:
            return _resolve(data, value[1], depth + 1, memo, active)
        return [_resolve(data, entry, depth + 1, memo, active) for entry in value]
    if isinstance(value, dict):
        return {key: _resolve(data, entry, depth + 1, memo, active) for key, entry in value.items()}
    return value


def parse_bootstrap(html: str) -> list[dict[str, Any]]:
    match = _NUXT_RE.search(html)
    if not match:
        raise ValueError("Prada response is missing __NUXT_DATA__")
    try:
        state = json.loads(match.group(1))
    except json.JSONDecodeError as exc:
        raise ValueError("Prada __NUXT_DATA__ is invalid JSON") from exc
    if not isinstance(state, list) or len(state) < 100:
        raise ValueError("Prada __NUXT_DATA__ has an unexpected shape")
    plp = next((entry for entry in state if isinstance(entry, dict) and "productGridHits" in entry), None)
    if not isinstance(plp, dict) or not isinstance(plp.get("productGridHits"), int):
        raise ValueError("Prada bootstrap has no productGridHits")
    refs = _resolve(state, plp["productGridHits"])
    products = [entry for entry in refs if isinstance(entry, dict) and entry.get("isProduct")]
    if not products:
        raise ValueError("Prada bootstrap contains no product records")
    return products


class PradaListingSpider(BaseListingSpider):
    name = "prada_listing"
    allowed_domains = ["prada.com", "www.prada.com"]
    categories = PRADA_CATEGORIES
    custom_settings = {
        "FEED_EXPORT_FIELDS": [
            "category", "item_id", "title", "url", "price", "currency",
            "image_url", "color", "availability", "page", "position",
            "source_url", "source", "raw", "timestamp",
        ],
    }

    async def start(self):
        selected = next((item for item in self.iter_categories() if item["url"] == self.resolve_target_url()), {})
        yield scrapy.Request(
            self.resolve_target_url(), callback=self.parse,
            meta={"category": selected.get("category") or self.category or "custom"},
            headers={"accept-language": "en-US,en;q=0.9", "user-agent": self.settings.get("USER_AGENT")},
        )

    def parse(self, response):
        if response.status != 200:
            raise RuntimeError(f"Prada listing returned HTTP {response.status}: {response.url}")
        try:
            products = parse_bootstrap(response.text)
        except ValueError as exc:
            raise RuntimeError(f"Could not parse Prada bootstrap at {response.url}: {exc}") from exc
        for position, product in enumerate(products, 1):
            price = product.get("formattedPrice")
            if isinstance(price, str):
                price = float(re.sub(r"[^0-9.]", "", price)) if re.search(r"\d", price) else None
            url = product.get("urlreconstructed")
            if isinstance(url, dict):
                url = url.get("en_US") or url.get("en_GB")
            images = product.get("images")
            image = images.get("PLPBKG") if isinstance(images, dict) else None
            title = product.get("productname")
            if isinstance(title, dict):
                title = title.get("en_US") or title.get("en_GB")
            color = product.get("color")
            if isinstance(color, dict):
                color = color.get("en_US") or color.get("en_GB")
            if isinstance(color, str):
                color = color.split("|||")[0] or None
            if isinstance(url, str) and url.startswith("/") and not url.startswith("/us/en/"):
                url = "/us/en" + url
            yield {
                "category": response.meta["category"],
                "item_id": product.get("objectid") or product.get("objectID"),
                "title": title,
                "url": urljoin("https://www.prada.com", url) if url else None,
                "price": price,
                "currency": "USD",
                "image_url": image,
                "color": color,
                "availability": product.get("availability"),
                "page": 1,
                "position": position,
                "source_url": response.url,
                "source": "prada_nuxt_data",
                "raw": {key: product.get(key) for key in (
                    "objectid", "parentvariant", "productname", "price",
                    "formattedPrice", "urlreconstructed", "images", "color",
                    "availability", "gender",
                )},
                "timestamp": datetime.utcnow().isoformat(),
            }
