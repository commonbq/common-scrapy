from __future__ import annotations

"""Coupang Korea listings parsed from the Next.js server bootstrap response."""

import re
from urllib.parse import urljoin, urlparse, parse_qs, urlencode, urlunparse

import scrapy

from common.spiders.base_listing_spider import BaseListingSpider
from common.spiders.coupang_categories import COUPANG_CATEGORIES


class CoupangListingSpider(BaseListingSpider):
    name = "coupang_listing"
    allowed_domains = ["coupang.com", "www.coupang.com", "coupangcdn.com"]
    categories = COUPANG_CATEGORIES
    custom_settings = {
        "HTTPERROR_ALLOW_ALL": True,
        "FEED_EXPORT_FIELDS": [
            "category", "department", "item_id", "title", "url", "image_url",
            "price", "original_price", "currency", "availability", "page",
            "position", "source_url", "source", "raw", "timestamp",
        ],
    }

    async def start(self):
        selected = self.category_entry(self.category) if self.category else None
        yield scrapy.Request(
            self.resolve_target_url(), callback=self.parse,
            meta={"category": self.category or "custom",
                  "department": selected.get("group") if selected else None,
                  "page": 1},
        )

    def parse(self, response: scrapy.http.Response):
        if response.status != 200:
            raise RuntimeError(f"Coupang listing returned HTTP {response.status}: {response.url}")
        if "access denied" in response.text.lower() or "captcha" in response.text.lower():
            raise RuntimeError("Coupang returned an access challenge; no alternate parsing path is used")

        cards = response.css('li[class*="ProductUnit_productUnit"]')
        if not cards:
            raise RuntimeError(f"Coupang Next.js listing bootstrap contained no product cards: {response.url}")

        for position, card in enumerate(cards, 1):
            link = card.css("a[href*='/vp/products/']")
            href = link.attrib.get("href")
            title = (card.css('[class*="ProductUnit_productName"]::text').get() or
                     card.css("img::attr(alt)").get() or "").strip()
            image = card.css("img::attr(src)").get()
            if image and image.startswith("//"):
                image = "https:" + image
            item_id = card.attrib.get("data-id")
            if href:
                match = re.search(r"/vp/products/(\d+)", href)
                item_id = match.group(1) if match else item_id
            price = _won(card.css('[class*="Price_priceValue"]::text').get())
            original_price = _won(card.css('[class*="PriceInfo_basePrice"]::text').get())
            card_text = " ".join(card.css("::text").getall())
            yield {
                "category": response.meta["category"],
                "department": response.meta.get("department"),
                "item_id": item_id,
                "title": title or None,
                "url": urljoin(response.url, href) if href else None,
                "image_url": image,
                "price": price,
                "original_price": original_price,
                "currency": "KRW" if price is not None else None,
                "availability": "out_of_stock" if "품절" in card_text else None,
                "page": response.meta["page"],
                "position": position,
                "source_url": response.url,
                "source": "coupang_next_bootstrap",
                "raw": {"name": title, "href": href,
                        "price_text": card.css('[class*="Price_priceValue"]::text').get(),
                        "original_price_text": card.css('[class*="PriceInfo_basePrice"]::text').get(),
                        "image": image},
            }

        if response.meta["page"] >= self.max_pages:
            return
        next_page = response.meta["page"] + 1
        next_url = _page_url(response.url, next_page)
        yield scrapy.Request(
            next_url, callback=self.parse,
            meta={**response.meta, "page": next_page},
        )


def _won(value: str | None) -> float | None:
    if not value:
        return None
    digits = re.sub(r"[^\d]", "", value)
    return float(digits) if digits else None


def _page_url(url: str, page: int) -> str:
    parts = urlparse(url)
    query = parse_qs(parts.query)
    query["page"] = [str(page)]
    return urlunparse(parts._replace(query=urlencode(query, doseq=True)))
