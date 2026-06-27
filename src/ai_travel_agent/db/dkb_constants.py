TTL_BY_CATEGORY: dict[str, int] = {
    "cuisine":              180,
    "attractions":          90,
    "tips":                 90,
    "transport":            60,
    "specific_restaurants": 7,
    "specific_hotels":      3,
    "weather_patterns":     180,
}

CATEGORIES = list(TTL_BY_CATEGORY.keys())

# Minimum cosine similarity score to use a semantic search result
SEMANTIC_SCORE_THRESHOLD = 0.75

# Fixed tag vocabularies for the `attractions` and `cuisines` tables.
ATTRACTION_TAGS: list[str] = [
    # Nature & outdoors
    "beach", "island", "mountain", "waterfall", "cave", "national_park", "lake", "river", "garden",
    # Culture, history & religion
    "temple", "pagoda", "church", "museum", "historical", "heritage_site", "monument",
    "art_gallery", "architecture",
    # Activities
    "adventure", "hiking", "water_sports", "cruise", "theme_park", "zoo", "aquarium",
    # Leisure & vibe
    "shopping", "local_market", "nightlife", "viewpoint", "family", "romantic",
    "cultural", "wellness",
]

CUISINE_TAGS: list[str] = [
    "street_food", "seafood", "vegetarian", "vegan", "noodle", "dessert",
    "local_specialty", "spicy", "bbq", "fine_dining",
]

# Canonical destination names used as `destination` keys in the `attractions` and
# `cuisines` tables. Single source of truth — also used by scripts/seed_kb.py as the
# default seed list.
CANONICAL_DESTINATIONS: list[str] = [
    "Hanoi", "Ho Chi Minh City", "Da Nang", "Hoi An", "Hue", "Sapa", "Ha Long Bay",
    "Phu Quoc", "Nha Trang", "Da Lat", "Ninh Binh", "Can Tho", "Vung Tau",
    "Hai Phong", "Ha Giang", "Quy Nhon", "Dien Bien Phu",
]
