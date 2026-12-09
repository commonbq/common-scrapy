"""LEGO US category inventory captured from the storefront navigation."""

LEGO_BASE_URL = "https://www.lego.com"

LEGO_CATEGORIES: dict[str, dict[str, dict[str, str]]] = {
    "all": {
        slug: {
            "url": f"{LEGO_BASE_URL}/en-us/categories/{path}",
            "name": slug.replace("-", " ").title(),
        }
        for slug, path in {
            "adults-welcome": "adults-welcome",
            "adults-welcome-products": "adults-welcome-products",
            "animals": "animals",
            "apparel-us": "apparel-us",
            "arts-and-crafts": "arts-and-crafts",
            "bestsellers": "bestsellers",
            "buildings": "buildings",
            "cars": "cars",
            "coding-for-kids": "coding-for-kids",
            "coming-soon": "coming-soon",
            "dragons": "dragons",
            "exclusives": "exclusives",
            "f1": "f1",
            "fantasy": "fantasy",
            "football-gifts-toys": "football/football-gifts-toys",
            "gaming": "gaming",
            "interests": "interests",
            "last-chance-to-buy": "last-chance-to-buy",
            "learn-to-build": "learn-to-build",
            "lego-sets-inspired-by-tv": "lego-sets-inspired-by-tv",
            "lego-sports-toys": "lego-sports-toys",
            "movies": "movies",
            "music": "music",
            "new-sets-and-products": "new-sets-and-products",
            "ninjas": "ninjas",
            "preschool": "preschool",
            "real-life-heroes": "real-life-heroes",
            "robots-for-kids": "robots-for-kids",
            "seasonal": "seasonal",
            "stem": "stem",
            "throws-blankets": "throws-blankets",
            "travel": "travel",
            "vehicles": "vehicles",
            "trains": "vehicles/trains",
        }.items()
    }
}
