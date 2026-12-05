from __future__ import annotations

"""Apple App Store app discovery and customer reviews via Apple's public APIs."""

import json
from typing import Any
from urllib.parse import urlencode

import scrapy

from common.spiders.apple_appstore_categories import APPLE_APPSTORE_CATEGORIES


class AppleAppStoreReviewsSpider(scrapy.Spider):
    name = "apple_appstore_reviews"
    allowed_domains = ["itunes.apple.com"]
    categories = APPLE_APPSTORE_CATEGORIES
    custom_settings = {
        "FEED_EXPORT_FIELDS": [
            "category", "app_id", "app_name", "app_url", "developer", "genre",
            "rating", "rating_count", "review_id", "review_title", "review",
            "review_rating", "review_version", "review_date", "reviewer",
            "timestamp",
        ],
        "DOWNLOAD_DELAY": 0.2,
    }

    def __init__(self, category: str = "games", max_apps: int = 10, max_pages: int = 2, **kwargs: Any):
        super().__init__(**kwargs)
        self.category = category
        self.max_apps = max(1, int(max_apps))
        self.max_pages = max(1, int(max_pages))
        entry = self.categories["apps"].get(category)
        if not entry:
            raise ValueError(f"Unknown category {category!r}; choose from {', '.join(self.categories['apps'])}")
        self.genre = entry

    def start_requests(self):
        url = "https://itunes.apple.com/search"
        query = urlencode({"term": self.genre["term"], "entity": "software", "limit": min(self.max_apps, 200),
                           "country": "us", "genreId": self.genre["genre_id"]})
        yield scrapy.Request(
            f"{url}?{query}",
            callback=self.parse_search,
        )

    def parse_search(self, response):
        payload = json.loads(response.text)
        results = payload.get("results", [])[: self.max_apps]
        for app in results:
            app_id = app.get("trackId")
            if not app_id:
                continue
            meta = {"category": self.category, "app": app}
            url = f"https://itunes.apple.com/us/rss/customerreviews/page=1/id={app_id}/sortby=mostrecent/json"
            yield scrapy.Request(url, callback=self.parse_reviews, meta=meta)

    def parse_reviews(self, response):
        app = response.meta["app"]
        try:
            feed = json.loads(response.text).get("feed", {})
        except (ValueError, AttributeError):
            self.logger.warning("Invalid review API response for app %s", app.get("trackId"))
            return
        entries = feed.get("entry", [])
        if isinstance(entries, dict):
            entries = [entries]
        for entry in entries:
            if "im:rating" not in entry:
                continue  # RSS metadata entry, not a customer review
            yield {
                "category": response.meta["category"],
                "app_id": app.get("trackId"),
                "app_name": app.get("trackName"),
                "app_url": app.get("trackViewUrl"),
                "developer": app.get("artistName"),
                "genre": app.get("primaryGenreName"),
                "rating": app.get("averageUserRating"),
                "rating_count": app.get("userRatingCount"),
                "review_id": _label(entry.get("id")),
                "review_title": _label(entry.get("title")),
                "review": _label(entry.get("content")),
                "review_rating": _label(entry.get("im:rating")),
                "review_version": _label(entry.get("im:version")),
                "review_date": _label(entry.get("updated")),
                "reviewer": _label(entry.get("author", {}).get("name")),
            }
        page = int(response.url.split("/page=")[1].split("/")[0])
        if page < self.max_pages and entries:
            app_id = app.get("trackId")
            url = f"https://itunes.apple.com/us/rss/customerreviews/page={page + 1}/id={app_id}/sortby=mostrecent/json"
            yield scrapy.Request(url, callback=self.parse_reviews, meta=response.meta)


def _label(value):
    return value.get("label") if isinstance(value, dict) else value
