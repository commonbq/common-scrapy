"""Google Shopping listing spider using a single server-delivered data source."""

from __future__ import annotations

import re
from urllib.parse import parse_qs, urlparse

import scrapy
from dotenv import dotenv_values

from common.spiders.base_listing_spider import BaseListingSpider
from common.spiders.google_shopping_categories import GOOGLE_SHOPPING_CATEGORIES


class GoogleShoppingListingSpider(BaseListingSpider):
    name = "google_shopping_listing"
    allowed_domains = ["google.com", "www.google.com"]
    categories = GOOGLE_SHOPPING_CATEGORIES
    custom_settings = {
        "FEED_EXPORT_FIELDS": [
            "product_id", "offer_id", "group_id", "item_id", "title", "price",
            "currency", "seller", "rating", "review_count", "image_url", "url",
            "category", "shelf", "position", "query", "listing_url", "timestamp",
        ],
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.proxy = dotenv_values(".env").get("SCRAPEOPS_PROXY")

    async def start(self):
        entry = self.category_entry(self.category)
        target = self.url or self.category_url or (entry.get("url") if isinstance(entry, dict) else entry)
        if not target:
            raise ValueError(f"Unknown category {self.category!r}; choose one of {self.available_categories()}")
        yield scrapy.Request(
            target, callback=self.parse_listing,
            meta={"category": self.category, "proxy": self.proxy},
            headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
                     "Accept-Language": "en-US,en;q=0.9"},
        )

    @staticmethod
    def _price(label):
        match = re.search(r"Current Price:\s*([^.]*(?:\.\d{2})?)", label)
        if not match:
            return None, None
        value = match.group(1).strip()
        currency = "USD" if "$" in value else None
        number = re.sub(r"[^\d.]", "", value)
        try:
            return float(number), currency
        except ValueError:
            return None, currency

    def parse_listing(self, response):
        seen = set()
        positions = {}
        cards = response.css("div.liKJmf[data-pid]")
        for card in cards:
            pid = card.attrib.get("data-pid")
            # Product cards have a viewer entry point; exclude unrelated search widgets.
            viewer = card.css('product-viewer-entrypoint [role="button"][aria-label]')
            if not pid or not viewer:
                continue
            button = viewer[0]
            label = button.attrib.get("aria-label", "")
            shelf_node = card.xpath("ancestor::*[@role='list'][1]")
            shelf = shelf_node.attrib.get("aria-label") if shelf_node else None
            identity = (pid, card.attrib.get("data-oid"))
            if identity in seen:
                continue
            seen.add(identity)
            positions[shelf] = positions.get(shelf, 0) + 1
            price, currency = self._price(label)
            title = re.split(r"\.\s+(?:\d+% OFF|Current Price:)", label, maxsplit=1)[0].strip()
            title = re.sub(r"\s+Go to product viewer for this item\.?$", "", title)
            query = parse_qs(urlparse(response.url).query).get("q", [None])[0]
            image = card.css("img[src]").attrib.get("src")
            link = card.css("a[href]").attrib.get("href")
            rating_match = re.search(r"Rated\s+([\d.]+)\s+out of 5\.\s*([\d,]+)\s+reviews", label)
            seller_match = re.search(r"\.\s+([^.]*(?:& more|Store|delivery|shipping|retailer)[^.]*)", label, re.I)
            yield {
                "product_id": pid, "offer_id": card.attrib.get("data-oid"),
                "group_id": card.attrib.get("data-gid"), "item_id": card.attrib.get("data-iid"),
                "title": title or None, "price": price, "currency": currency,
                "seller": seller_match.group(1).strip() if seller_match else None,
                "rating": float(rating_match.group(1)) if rating_match else None,
                "review_count": int(rating_match.group(2).replace(",", "")) if rating_match else None,
                "image_url": image if image and not image.startswith("data:") else None,
                "url": response.urljoin(link) if link else None,
                "category": self.category, "shelf": shelf,
                "position": positions[shelf], "query": query,
                "listing_url": response.url, "timestamp": self.get_timestamp(),
            }
        if not seen:
            self.logger.error("No Google Shopping product cards found at %s", response.url)
