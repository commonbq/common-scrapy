from __future__ import annotations

"""LEGO US listings extracted exclusively from the Next.js Apollo bootstrap."""

import json
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import scrapy

from common.spiders.base_listing_spider import BaseListingSpider
from common.spiders.lego_categories import LEGO_CATEGORIES


class LegoListingSpider(BaseListingSpider):
    name = "lego_listing"
    allowed_domains = ["lego.com", "www.lego.com", "localhost", "127.0.0.1"]
    categories = LEGO_CATEGORIES
    require_category_arg = False

    custom_settings = {
        "HTTPERROR_ALLOW_ALL": True,
        "FEED_EXPORT_FIELDS": [
            "category", "category_url", "item_id", "product_code", "title",
            "url", "image_url", "price", "currency", "page", "position",
            "total_count", "source_url", "source", "raw", "timestamp",
        ],
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if not (self.category or self.category_url or self.url):
            raise ValueError("Provide -a category=<slug> or category_url=<LEGO category URL>.")

    def start_requests(self):
        entry = self._resolve_entry()
        yield self._request(entry["url"], entry["category"], entry["name"], 1)

    def _resolve_entry(self):
        wanted = self.category or ""
        raw_url = self.category_url or self.url
        if raw_url:
            wanted = urlsplit(raw_url).path.rstrip("/").split("/")[-1]
            if wanted not in {leaf["url"].rstrip("/").split("/")[-1] for leaf in self.iter_categories()}:
                return {"category": wanted, "name": wanted.replace("-", " ").title(), "url": raw_url}
        for entry in self.iter_categories():
            if entry["category"].casefold() == wanted.casefold():
                return entry
        raise ValueError(f"Unknown LEGO category {wanted!r}; see lego_categories.py")

    def _request(self, category_url: str, category: str, name: str, page: int):
        parts = urlsplit(category_url)
        query = dict(parse_qsl(parts.query))
        if page > 1:
            query["page"] = str(page)
        url = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))
        return scrapy.Request(
            url, callback=self.parse_listing,
            meta={"category": category, "category_name": name,
                  "category_url": category_url, "page": page},
            dont_filter=True,
        )

    @staticmethod
    def _apollo_cache(data: dict[str, Any]) -> dict[str, Any]:
        """Find the normalized Apollo entity cache in common Next data layouts."""
        pending = [data]
        while pending:
            value = pending.pop()
            if isinstance(value, dict):
                if "ROOT_QUERY" in value and isinstance(value["ROOT_QUERY"], dict):
                    return value
                pending.extend(value.values())
            elif isinstance(value, list):
                pending.extend(value)
        return {}

    @staticmethod
    def _deref(value: Any, cache: dict[str, Any], seen: set[str] | None = None):
        seen = seen or set()
        if isinstance(value, dict):
            ref = value.get("__ref")
            if ref and ref not in seen and ref in cache:
                yield from LegoListingSpider._deref(cache[ref], cache, seen | {ref})
            else:
                yield value
                for child in value.values():
                    if isinstance(child, (dict, list)):
                        yield from LegoListingSpider._deref(child, cache, seen)
        elif isinstance(value, list):
            for child in value:
                yield from LegoListingSpider._deref(child, cache, seen)

    @staticmethod
    def _price(product: dict[str, Any], cache: dict[str, Any]):
        ref = product.get("variant", {}).get("__ref") if isinstance(product.get("variant"), dict) else None
        variant = cache.get(ref, {}) if ref else product.get("variant", {})
        price = variant.get("price", {}) if isinstance(variant, dict) else {}
        if isinstance(price, dict):
            amount = price.get("centAmount")
            if amount is not None:
                try:
                    return round(float(amount) / 100, 2), price.get("currencyCode")
                except (ValueError, TypeError):
                    pass
            return price.get("formattedAmount"), price.get("currencyCode")
        return None, None

    def parse_listing(self, response):
        if response.status >= 400:
            raise RuntimeError(f"LEGO category request failed: HTTP {response.status} {response.url}")
        scripts = response.css('script#__NEXT_DATA__::text').getall()
        if not scripts:
            raise RuntimeError(f"LEGO page has no __NEXT_DATA__ bootstrap: {response.url}")
        data = json.loads(scripts[0])
        cache = self._apollo_cache(data)
        root = cache.get("ROOT_QUERY", {})
        listing_value = next((v for k, v in root.items() if k.startswith("productListing(")), None)
        if listing_value is None:
            raise RuntimeError(f"LEGO bootstrap lacks productListing state: {response.url}")
        listings = list(self._deref(listing_value, cache))
        listing = next((v for v in listings if v.get("__typename") == "ProductListingPage"), None)
        if listing is None:
            listing = next((v for v in listings if "tiles" in v), {})
        pagination = listing.get("pagination", {}) if isinstance(listing, dict) else {}
        total = pagination.get("totalProducts") or pagination.get("totalCount")
        current_page = int(response.meta["page"])
        products = []
        for obj in self._deref(listing.get("tiles", []), cache):
            if obj.get("__typename") in {"SingleVariantProduct", "Product"} and obj.get("productCode"):
                products.append(obj)
        # Some catalog builds put product references one level deeper in ProductTile.
        if not products:
            for obj in cache.values():
                if isinstance(obj, dict) and obj.get("__typename") in {"SingleVariantProduct", "Product"} and obj.get("productCode"):
                    products.append(obj)
        deduped = []
        seen = set()
        for product in products:
            code = str(product.get("productCode") or product.get("id") or "")
            if code and code not in seen:
                seen.add(code)
                deduped.append(product)
        for position, product in enumerate(deduped, 1):
            price, currency = self._price(product, cache)
            pdp_path = product.get("pdpPath") or f"/en-us/product/{product.get('slug', '')}"
            yield {
                "category": response.meta["category"],
                "category_url": response.meta["category_url"],
                "item_id": product.get("productCode") or product.get("id"),
                "product_code": product.get("productCode"),
                "title": product.get("name"),
                "url": response.urljoin(pdp_path),
                "image_url": product.get("primaryImage"),
                "price": price,
                "currency": currency,
                "page": current_page,
                "position": (current_page - 1) * len(deduped) + position,
                "total_count": total,
                "source_url": response.url,
                "source": "lego_next_apollo_bootstrap",
                "raw": product,
                "timestamp": self.get_timestamp().isoformat(),
            }
        next_page = pagination.get("nextPage")
        total_pages = pagination.get("totalPages")
        if deduped and next_page and (not total_pages or int(next_page) <= int(total_pages)) and int(next_page) <= self.max_pages:
            yield self._request(response.meta["category_url"], response.meta["category"], response.meta["category_name"], int(next_page))
