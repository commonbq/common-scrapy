from __future__ import annotations

"""Crunchbase organization listings from the server-rendered Angular page."""

import re
from urllib.parse import quote, unquote, urlsplit, urlunsplit

import scrapy

from common.spiders.base_listing_spider import BaseListingSpider
from common.spiders.crunchbase_categories import CRUNCHBASE_CATEGORIES


class CrunchbaseListingSpider(BaseListingSpider):
    name = "crunchbase_listing"
    allowed_domains = ["crunchbase.com", "www.crunchbase.com"]
    categories = CRUNCHBASE_CATEGORIES

    custom_settings = {
        "FEED_EXPORT_FIELDS": [
            "item_id", "title", "url", "category", "categories", "description",
            "location", "funding_total", "funding_stage", "source", "raw",
        ],
        "CONCURRENT_REQUESTS_PER_DOMAIN": 1,
        "DOWNLOAD_DELAY": 1,
        "HTTPERROR_ALLOW_ALL": True,
    }

    _ORG_PATH = re.compile(r"^/organization/([^/?#]+)$")

    @staticmethod
    def _render_proxy(proxy: str | None) -> str | None:
        """Request the known working ScrapeOps route without exposing credentials."""
        if not proxy:
            return None
        parts = urlsplit(proxy)
        if not parts.username:
            return proxy
        username = unquote(parts.username)
        # Avoid duplicating route options if the configured proxy already has them.
        if "residential=true" not in username:
            username += ".residential=true.bypass=5.render_js=true"
        auth = quote(username, safe=".:_")
        if parts.password is not None:
            auth += ":" + quote(unquote(parts.password), safe="")
        return urlunsplit((parts.scheme, auth + "@" + parts.hostname + (f":{parts.port}" if parts.port else ""), parts.path, parts.query, parts.fragment))

    async def start(self):
        yield scrapy.Request(
            self.resolve_target_url(), callback=self.parse_page,
            meta={"proxy": self._render_proxy(self.settings.get("PROXY")), "page": 1},
            headers={"user-agent": self.settings.get("USER_AGENT")},
            dont_filter=True,
        )

    def parse_page(self, response):
        if response.status >= 400:
            raise RuntimeError(f"Crunchbase returned HTTP {response.status}: {response.url}")
        lower = response.text[:100000].lower()
        if any(marker in lower for marker in ("captcha", "access denied", "login to crunchbase", "failed to get successful response")):
            raise RuntimeError(f"Crunchbase returned a challenge, login gate, or proxy error: {response.url}")
        category = self.category or ""
        seen: set[str] = set()
        found = 0
        links = response.css('a[href^="/organization/"]')
        if not links:
            raise RuntimeError(f"Crunchbase listing markup is missing: {response.url}")
        for link in links:
            path = link.attrib.get("href", "")
            match = self._ORG_PATH.match(path)
            if not match:
                continue
            slug = match.group(1)
            name = link.attrib.get("title") or link.attrib.get("aria-label") or " ".join(link.css(".identifier-label::text").getall())
            if not isinstance(name, str) or not name.strip() or slug in seen:
                continue
            seen.add(slug)
            found += 1
            logo = link.css("identifier-image img::attr(src)").get()
            yield {
                "item_id": slug,
                "title": name.strip(),
                "url": response.urljoin(path),
                "category": category,
                "categories": [category] if category else [],
                "description": None,
                "location": None,
                "funding_total": None,
                "funding_stage": None,
                "source": "crunchbase_server_rendered_listing",
                "raw": {"logo_url": logo},
            }
        if not found:
            raise RuntimeError(f"Crunchbase listing contains no organizations: {response.url}")

        page = response.meta.get("page", 1)
        if page < self.max_pages:
            next_url = response.css('a[href*="page="]::attr(href)').get()
            if next_url:
                yield scrapy.Request(
                    response.urljoin(next_url), callback=self.parse_page,
                    meta={"proxy": self._render_proxy(self.settings.get("PROXY")), "page": page + 1},
                    headers={"user-agent": self.settings.get("USER_AGENT")},
                )
