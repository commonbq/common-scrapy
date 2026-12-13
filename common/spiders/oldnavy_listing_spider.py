from __future__ import annotations

import re
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

import scrapy

from common.spiders.base_listing_spider import BaseListingSpider
from common.spiders.oldnavy_categories import OLDNAVY_CATEGORIES


class OldNavyListingSpider(BaseListingSpider):
    """Old Navy product listings from server-rendered product cards only."""

    name = "oldnavy_listing"
    allowed_domains = ["gap.com", "oldnavy.gap.com"]
    categories = OLDNAVY_CATEGORIES

    custom_settings = {
        "FEED_EXPORT_FIELDS": [
            "category", "item_id", "title", "brand", "url", "image_url",
            "price", "original_price", "currency", "page", "position", "source", "timestamp",
        ],
    }

    def _selected(self):
        selected = self.category_targets(self.category)
        if selected is not None:
            return selected
        raise ValueError(f"Unknown category '{self.category}'. Available categories: {', '.join(self.available_categories())}")

    def start_requests(self):
        selected = self._selected()
        if self.url or self.category_url:
            selected = {"custom": self.resolve_target_url()}
        for category, url in selected.items():
            yield scrapy.Request(url, callback=self.parse, meta={"category": category, "page": 1})

    def parse(self, response):
        cards = response.css('[data-testid="plp_product-card"]')
        if response.meta["page"] == 1 and not cards:
            raise RuntimeError(f"Old Navy listing contained no server-rendered products: {response.url}")
        seen = set()
        for position, card in enumerate(cards, 1):
            link = card.css('a[href*="product.do"]::attr(href)').get()
            pid = (parse_qs(urlparse(link or "").query).get("pid") or [None])[0]
            if not pid:
                pid = re.sub(r"^product", "", card.attrib.get("id", "")) or None
            if not pid or pid in seen:
                continue
            seen.add(pid)
            title = card.css('h3.plp_product-card__name--on-redesign ::text').get()
            title = title or card.css('[data-testid="plp_product-name"] ::text').get()
            image = card.css("img::attr(src)").get()
            price_text = " ".join(card.css('[data-testid="plp_product-price"] ::text').getall())
            price = self._price(price_text)
            was_text = " ".join(card.css('[data-testid*="original-price"] ::text, .plp_product-card__price--strike ::text').getall())
            original = self._price(was_text)
            yield {
                "category": response.meta["category"], "item_id": pid,
                "title": title.strip() if title else None, "brand": "Old Navy",
                "url": response.urljoin(link) if link else None,
                "image_url": response.urljoin(image) if image else None,
                "price": price, "original_price": original, "currency": "USD" if price is not None else None,
                "page": response.meta["page"], "position": position,
                "source": "oldnavy_server_rendered_product_cards",
            }
        # The captured page exposes no verified continuation URL; avoid inventing pagination.

    @staticmethod
    def _price(value):
        match = re.search(r"\$\s*([\d,]+(?:\.\d{2})?)", value or "")
        return float(match.group(1).replace(",", "")) if match else None
