from __future__ import annotations

import html
import json
import re

import scrapy

from common.spiders.base_listing_spider import BaseListingSpider
from common.spiders.glassdoor_categories import GLASSDOOR_CATEGORIES


class GlassdoorListingSpider(BaseListingSpider):
    """Glassdoor US job listings parsed only from the Next.js Flight bootstrap."""

    name = "glassdoor_listing"
    allowed_domains = ["glassdoor.com", "www.glassdoor.com"]
    categories = GLASSDOOR_CATEGORIES
    custom_settings = {
        "FEED_EXPORT_FIELDS": [
            "category", "category_url", "page", "position", "item_id",
            "title", "company", "location", "salary", "url", "source", "raw",
        ],
    }

    def start_requests(self):
        for entry in self.iter_categories():
            if self.category and entry["category"] != self.category:
                continue
            yield scrapy.Request(entry["url"], callback=self.parse,
                                 meta={"category": entry["category"], "category_url": entry["url"]})

    @staticmethod
    def _flight_text(response):
        """Decode Next Flight script chunks, including JSON-escaped string framing."""
        chunks = []
        for script in response.xpath('//script/text()').getall():
            for match in re.finditer(r'__next_f\.push\(\s*\[\s*\d+\s*,\s*("(?:\\.|[^"\\])*")\s*\]\s*\)', script):
                try:
                    chunks.append(json.loads(match.group(1)))
                except json.JSONDecodeError:
                    continue
        return html.unescape("\n".join(chunks))

    @staticmethod
    def _array_after(text, key):
        for match in re.finditer(r'"' + re.escape(key) + r'"\s*:\s*', text):
            try:
                value, _ = json.JSONDecoder().raw_decode(text[match.end():])
            except json.JSONDecodeError:
                continue
            if isinstance(value, list) and value:
                return value
        return []

    def parse(self, response):
        text = self._flight_text(response)
        if not text or "searchResultsData" not in text:
            raise RuntimeError("Glassdoor response did not contain the expected Next Flight search bootstrap")
        listings = self._array_after(text, "jobListings")
        # The first jobListings key is the listing array within searchResultsData.
        if not listings:
            raise RuntimeError("Glassdoor Flight bootstrap contained no job listing records")
        category = response.meta["category"]
        for position, record in enumerate(listings, 1):
            if not isinstance(record, dict):
                continue
            overview = record.get("overview") or {}
            jobview = record.get("jobview") or {}
            job = jobview.get("job") or record.get("job") or {}
            header = jobview.get("header") or {}
            listing_id = job.get("listingId") or record.get("listingId") or record.get("jobId") or record.get("id")
            title = header.get("jobTitleText") or job.get("jobTitleText") or record.get("title")
            company = overview.get("shortName") or (header.get("employer") or {}).get("shortName") or record.get("employerName")
            location = header.get("locationName") or record.get("location") or record.get("locationName")
            salary = header.get("payPeriodAdjustedPay") or header.get("payRange") or record.get("salary")
            path = header.get("seoJobLink") or record.get("jobListingUrl") or record.get("jobUrl") or record.get("url")
            yield {
                "category": category, "category_url": response.meta["category_url"],
                "page": 1, "position": position, "item_id": str(listing_id) if listing_id else None,
                "title": title, "company": company, "location": location,
                "salary": salary,
                "url": response.urljoin(path) if path else None,
                "source": "next_flight_bootstrap", "raw": record,
            }
