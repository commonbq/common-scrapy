from __future__ import annotations

from html import unescape
import re
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

import scrapy
from parsel import Selector

from common.spiders.amazon_categories import AMAZON_CATEGORIES
from common.spiders.base_listing_spider import BaseListingSpider


class AmazonListingSpider(BaseListingSpider):
    name = "amazon_listing"
    allowed_domains = ["amazon.com", "www.amazon.com"]

    custom_settings = {
        "CONCURRENT_REQUESTS_PER_DOMAIN": 4,
        "DOWNLOAD_DELAY": 0,
        "DEPTH_LIMIT": 4,
        "FEED_EXPORT_FIELDS": [
            "asin",
            "title",
            "url",
            "imageUrl",
            "price",
            "rating",
            "reviewsCount",
            "isPrime",
            "isSponsored",
            "badge",
            "category",
            "subCategory",
            "page",
            "timestamp",
        ],
    }

    categories = AMAZON_CATEGORIES

    def start_requests(self):
        target_url = self.resolve_target_url()
        target_url = self._with_page(target_url, 1)
        yield scrapy.Request(
            target_url,
            callback=self.parse,
            meta={"page": 1, "category": self.category},
        )

    def parse(self, response: scrapy.http.Response):
        category = response.meta.get("category")
        current_page = int(response.meta.get("page", 1))
        sub_categories = []
        if current_page == 1:
            sub_categories = response.xpath(
                '//*[normalize-space()="Shop by category"]'
                '/ancestor::div[contains(concat(" ", normalize-space(@class), " "), '
                '" dcl-container-inner ")][1]'
                '//li[contains(concat(" ", normalize-space(@class), " "), '
                '" dcl-carousel-element ")]//a[contains(@href, "/b?") '
                'and contains(@href, "node=")]'
            )

            for sub_category_link in sub_categories:
                href = sub_category_link.attrib.get("href")
                sub_category = sub_category_link.xpath(
                    'normalize-space(.//div[contains(concat(" ", '
                    'normalize-space(@class), " "), " dcl-card-footer ")])'
                ).get()
                if not href or not sub_category:
                    continue
                sub_category_url = self._canonicalize_category_url(
                    response.urljoin(href)
                )
                yield scrapy.Request(
                    sub_category_url,
                    callback=self.parse,
                    meta={
                        "page": 1,
                        "category": category,
                        "sub_category": sub_category,
                    },
                )

        cards = response.css(
            'div.s-main-slot div[data-component-type="s-search-result"][data-asin]'
        )

        if not cards:
            # Amazon's newer CardsClient response embeds each product card as
            # escaped HTML in raw-html[data-payload]. Decode the payload so
            # the rest of the field extraction can use normal CSS selectors.
            cards = [
                Selector(text=unescape(payload), type="html")
                for payload in response.css(
                    'div[class*="_octopus-search-result-card_style_apbSearchResultItem"] '
                    'raw-html[data-payload]::attr(data-payload)'
                ).getall()
            ]

        if not cards and not sub_categories:
            title = (response.css("title::text").get() or "").strip()
            raise RuntimeError(
                f"No Amazon listing cards found (url={response.url}, "
                f"title={title[:120]!r})"
            )

        for card in cards:
            asin = (card.attrib.get("data-asin") or "").strip()
            if not asin:
                item_id = (
                    card.css(
                        '[data-csa-c-item-id^="amzn1.asin."]::attr(data-csa-c-item-id)'
                    ).get()
                    or ""
                ).strip()
                asin_match = re.match(r"^amzn1\.asin\.([A-Z0-9]{10})$", item_id)
                asin = asin_match.group(1) if asin_match else ""
            if not asin:
                continue

            title = (
                card.css("h2 a span::text").get()
                or card.css("h2 span::text").get()
                or ""
            ).strip()
            product_href = (
                card.css("h2 a::attr(href)").get()
                or card.css("a.a-link-normal.s-no-outline::attr(href)").get()
                or card.css(f'a[href*="/dp/{asin}"]::attr(href)').get()
            )
            product_url = (
                response.urljoin(product_href)
                if product_href
                else f"https://www.amazon.com/dp/{asin}"
            )
            image_url = card.css("img.s-image::attr(src)").get()
            rating_text = (card.css("span.a-icon-alt::text").get() or "").strip()
            reviews_text = (
                card.css('a[href*="#customerReviews"] span::text').get()
                or card.css('span[aria-label$="ratings"]::text').get()
                or card.css("span.a-size-base.s-underline-text::text").get()
                or ""
            ).strip()
            price_whole = (card.css("span.a-price-whole::text").get() or "").strip()
            price_fraction = (
                card.css("span.a-price-fraction::text").get() or ""
            ).strip()

            price = None
            if price_whole:
                whole = price_whole.replace(",", "").replace(".", "")
                if whole.isdigit():
                    price = float(f"{whole}.{price_fraction or '00'}")

            badge = (
                card.css("div.puis-status-badge-container.a-section span::text").get()
                or ""
            )
            badge = "" if "in cart" in badge.lower() else badge.strip()
            yield {
                "asin": asin,
                "title": title,
                "url": product_url,
                "imageUrl": image_url,
                "price": price,
                "rating": self._extract_float(rating_text),
                "reviewsCount": self._extract_int(reviews_text),
                "isPrime": bool(card.css("i.a-icon-prime, span.a-prime-icon")),
                "isSponsored": bool(
                    card.xpath('.//*[contains(normalize-space(.), "Sponsored")]')
                ),
                "badge": badge,
                "category": category,
                "subCategory": response.meta.get("sub_category"),
                "page": current_page,
            }

        if current_page >= self.max_pages:
            return

        next_href = response.css(
            "a.s-pagination-next:not(.s-pagination-disabled)::attr(href)"
        ).get()
        if next_href:
            yield response.follow(
                next_href,
                callback=self.parse,
                meta={
                    "page": current_page + 1,
                    "category": category,
                    "sub_category": response.meta.get("sub_category"),
                },
            )
            return

        next_url = self._with_page(response.url, current_page + 1)
        yield scrapy.Request(
            next_url,
            callback=self.parse,
            meta={
                "page": current_page + 1,
                "category": category,
                "sub_category": response.meta.get("sub_category"),
            },
        )

    @staticmethod
    def _with_page(url: str, page: int) -> str:
        parts = urlparse(url)
        qs = parse_qs(parts.query)
        qs["page"] = [str(page)]
        return urlunparse(parts._replace(query=urlencode(qs, doseq=True)))

    @staticmethod
    def _canonicalize_category_url(url: str) -> str:
        """Remove Amazon tracking parameters from browse-node URLs.

        Amazon commonly links the same category node with different ``pf_rd_*``
        and ``ref_`` values. Keeping only the node ID gives Scrapy a stable
        request fingerprint so its duplicate filter can collapse those links.
        """
        parts = urlparse(url)
        node = (parse_qs(parts.query).get("node") or [None])[0]
        if not node:
            return url
        return urlunparse(
            parts._replace(
                path="/b",
                params="",
                query=urlencode({"node": node}),
                fragment="",
            )
        )

    def _extract_float(self, text: str) -> float | None:
        match = re.search(r"(\d+(?:\.\d+)?)", text)
        return float(match.group(1)) if match else None

    def _extract_int(self, text: str) -> int | None:
        compact = text.replace(",", "").strip().lower()
        short = re.search(r"(\d+(?:\.\d+)?)\s*([km])", compact)
        if short:
            base = float(short.group(1))
            mult = 1_000 if short.group(2) == "k" else 1_000_000
            return int(base * mult)

        cleaned = re.sub(r"[^\d]", "", compact)
        return int(cleaned) if cleaned else None
