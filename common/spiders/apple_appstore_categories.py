"""Apple App Store genres used by the iTunes Search API."""

APPLE_APPSTORE_CATEGORIES: dict[str, dict[str, dict[str, int | str]]] = {
    "apps": {
        "books": {"genre_id": 6018, "term": "books"},
        "business": {"genre_id": 6000, "term": "business"},
        "education": {"genre_id": 6017, "term": "education"},
        "entertainment": {"genre_id": 6016, "term": "entertainment"},
        "finance": {"genre_id": 6015, "term": "finance"},
        "games": {"genre_id": 6014, "term": "games"},
        "health_fitness": {"genre_id": 6013, "term": "health fitness"},
        "lifestyle": {"genre_id": 6012, "term": "lifestyle"},
        "music": {"genre_id": 6011, "term": "music"},
        "news": {"genre_id": 6009, "term": "news"},
        "photo_video": {"genre_id": 6008, "term": "photo video"},
        "shopping": {"genre_id": 6024, "term": "shopping"},
        "social_networking": {"genre_id": 6005, "term": "social networking"},
        "sports": {"genre_id": 6004, "term": "sports"},
        "travel": {"genre_id": 6003, "term": "travel"},
        "weather": {"genre_id": 6001, "term": "weather"},
    }
}
