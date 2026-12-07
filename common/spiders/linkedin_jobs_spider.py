from __future__ import annotations

from urllib.parse import urlencode, urlparse, urlunparse, parse_qsl

import scrapy

from common.spiders.base_listing_spider import BaseListingSpider
from common.spiders.linkedin_jobs_categories import LINKEDIN_JOB_CATEGORIES


class LinkedinJobsSpider(BaseListingSpider):
    """Public LinkedIn job listings from server-rendered search cards."""

    name = "linkedin_jobs"
    allowed_domains = ["linkedin.com", "www.linkedin.com"]
    categories = LINKEDIN_JOB_CATEGORIES
    page_size = 25

    custom_settings = {
        "DOWNLOAD_DELAY": 1,
        "FEED_EXPORT_FIELDS": [
            "item_id", "title", "company", "location", "url", "posted_at",
            "employment_type", "category", "subcategory", "listing_url",
            "page", "source",
        ],
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._seen_jobs: set[str] = set()

    def start_requests(self):
        for entry in self.iter_categories():
            if entry["category"] != self.category:
                continue
            self.listing_url = entry["url"]
            yield scrapy.Request(
                entry["url"], callback=self.parse_listing,
                headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/131.0 Safari/537.36"},
                meta={"category": self.category, "page": 1, "listing_url": entry["url"]},
            )

    def parse_listing(self, response):
        page = int(response.meta["page"])
        cards = response.css("li .base-search-card")
        if not cards:
            raise RuntimeError(f"LinkedIn job cards unavailable ({response.status}): {response.url}")
        for card in cards:
            urn = card.attrib.get("data-entity-urn", "")
            job_id = urn.rsplit(":", 1)[-1] if urn else ""
            link = card.css("a.base-card__full-link::attr(href)").get()
            if not job_id and link:
                job_id = urlparse(link).path.rstrip("/").rsplit("-", 1)[-1]
            if not job_id or job_id in self._seen_jobs:
                continue
            self._seen_jobs.add(job_id)
            company = card.css(
                ".base-search-card__subtitle a::text, .base-search-card__subtitle::text, "
                ".base-search-card__subtitle *::text, .hidden-nested-link::text"
            ).get(default="").strip()
            if not company and link:
                # The public result card's job permalink includes its employer slug.
                slug = urlparse(link).path.rsplit("/", 1)[-1]
                company_slug = slug.rsplit("-", 1)[0].rsplit("-at-", 1)
                if len(company_slug) == 2:
                    company = company_slug[1].rsplit("-", 1)[-1].replace("-", " ")
            posted = card.css("time::attr(datetime)").get() or card.css("time::text").get()
            employment = card.css(".job-search-card__employment-status::text").get()
            yield {
                "item_id": job_id,
                "title": card.css(".base-search-card__title::text").get(default="").strip(),
                "company": company,
                "location": card.css(".job-search-card__location::text").get(default="").strip(),
                "url": link.split("?", 1)[0] if link else None,
                "posted_at": posted.strip() if posted else None,
                "employment_type": employment.strip() if employment else None,
                "category": response.meta["category"],
                "subcategory": response.meta["category"],
                "listing_url": response.meta["listing_url"],
                "page": page,
                "source": "linkedin_public_jobs",
            }

        if page < self.args.max_pages and len(cards) >= self.page_size:
            parsed = urlparse(response.url)
            query = dict(parse_qsl(parsed.query, keep_blank_values=True))
            query["start"] = str(page * self.page_size)
            next_url = urlunparse(parsed._replace(query=urlencode(query)))
            yield response.follow(
                next_url, callback=self.parse_listing,
                meta={**response.meta, "page": page + 1},
            )
