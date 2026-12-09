"""Seed taxonomy for Mouser US. The spider expands this from live navigation."""

MOUSER_BASE_URL = "https://www.mouser.com"
MOUSER_CATEGORIES = {
    "Mouser": {
        name: {"url": f"{MOUSER_BASE_URL}/en/c/{slug}/", "department": name}
        for name, slug in {
            "Connectors": "connectors", "Electromechanical": "electromechanical",
            "Embedded Solutions": "embedded-solutions", "Passive Components": "passive-components",
            "Power": "power", "Semiconductors": "semiconductors", "Sensors": "sensors",
        }.items()
    }
}
