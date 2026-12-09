from __future__ import annotations

import re
from urllib.parse import urljoin

import scrapy

from common.spiders.base_listing_spider import BaseListingSpider
from common.spiders.mouser_categories import MOUSER_BASE_URL, MOUSER_CATEGORIES


class MouserListingSpider(BaseListingSpider):
    """Mouser product listings from server-rendered category and product rows."""

    name = "mouser_listing"
    allowed_domains = ["mouser.com", "www.mouser.com"]
    categories = MOUSER_CATEGORIES
    custom_settings = {
        "CONCURRENT_REQUESTS_PER_DOMAIN": 1,
        "DOWNLOAD_DELAY": 0.5,
        "FEED_EXPORT_FIELDS": [
            "category", "department", "subcategory", "category_url", "product_id",
            "title", "manufacturer", "manufacturer_part_number", "mouser_part_number",
            "url", "image_url", "price", "currency", "stock", "availability",
            "page", "position", "source_url", "source", "timestamp",
        ],
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._seen = set()

    def start_requests(self):
        target = self.resolve_target_url()
        entry = next((c for c in self.iter_categories() if c["url"] == target), {})
        yield scrapy.Request(target, callback=self.parse, headers=self._headers(), meta={
            "category": self.category or "custom", "department": entry.get("department"),
            "category_url": target, "page": 1,
        })

    @staticmethod
    def _headers():
        return {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/126.0.0.0 Safari/537.36",
                "Accept-Language": "en-US,en;q=0.9"}

    def parse(self, response):
        if response.status != 200:
            raise RuntimeError(f"Mouser returned HTTP {response.status} for {response.url}")
        page = int(response.meta["page"])
        rows = response.css(".product-container-selector")
        for pos, row in enumerate(rows, 1):
            text = " ".join(row.xpath(".//text()[normalize-space()]").getall())
            mfr = self._label(text, r"(?:Manufacturer|Mfr\.?):?\s*(.+?)(?=\s+(?:Mfr\.? Part|Mouser Part|\d+\s+In Stock)|$)")
            mfrpn = self._label(text, r"Mfr\.? Part\s*#\s*([^\s]+)")
            pn = self._label(text, r"Mouser Part\s*#\s*([^\s]+)")
            link = row.css("a[href*='/ProductDetail/']::attr(href), a[href*='/Product/']::attr(href)").get()
            title = row.css("a.product-title::text, .product-title a::text, a[aria-label]::attr(aria-label)").get()
            if not title:
                title = next((s.strip() for s in row.css("a::text").getall() if len(s.strip()) > 8), None)
            key = pn or (urljoin(response.url, link) if link else title)
            if not key or key in self._seen:
                continue
            self._seen.add(key)
            price = self._label(text, r"\$\s*([\d,]+\.\d{2,4})")
            stock = self._label(text, r"([\d,]+\s+(?:In Stock|Available))")
            image = row.css("img::attr(src), img::attr(data-src)").get()
            yield {
                "category": response.meta["category"], "department": response.meta.get("department"),
                "subcategory": response.meta.get("subcategory"), "category_url": response.meta["category_url"],
                "product_id": pn or mfrpn, "title": title.strip() if title else None,
                "manufacturer": mfr, "manufacturer_part_number": mfrpn, "mouser_part_number": pn,
                "url": urljoin(response.url, link) if link else None,
                "image_url": urljoin(response.url, image) if image else None,
                "price": self._money(price), "currency": "USD", "stock": stock,
                "availability": "in_stock" if stock else None, "page": page, "position": pos,
                "source_url": response.url, "source": "mouser_ssr_html", "timestamp": self.job_timestamp,
            }

        # Discover the nested taxonomy from live category navigation, exposing
        # subcategories in the same crawl rather than restricting discovery to a fixture.
        if page == 1:
            for anchor in response.css("a.SearchResultsSubLevelCategory"):
                href = anchor.attrib.get("href")
                label = " ".join(anchor.css("::text").getall()).strip()
                if href and label:
                    yield response.follow(href, callback=self.parse, headers=self._headers(), meta={
                        **response.meta, "category": label, "subcategory": label,
                        "category_url": urljoin(response.url, href), "page": 1,
                    })
        if page >= self.max_pages:
            return
        current = response.url
        page_links = response.css("a[href*='page=']::attr(href), a[href*='Page=']::attr(href)").getall()
        next_url = next((urljoin(current, href) for href in page_links
                         if re.search(r"(?:page|Page)=" + str(page + 1) + r"(?:&|$)", href)), None)
        if next_url:
            yield scrapy.Request(next_url, callback=self.parse, headers=self._headers(), meta={**response.meta, "page": page + 1})

    @staticmethod
    def _label(text, pattern):
        match = re.search(pattern, text, re.I)
        return match.group(1).strip() if match else None

    @staticmethod
    def _money(value):
        try:
            return float(value.replace(",", "")) if value else None
        except ValueError:
            return None
