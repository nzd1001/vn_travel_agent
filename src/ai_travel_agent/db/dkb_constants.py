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
