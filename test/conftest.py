"""Pytest configuration for the test suite.

Excludes manual live-endpoint scripts from collection: they hit real APIs,
require keys in .env, and some execute at import time. Run them directly,
e.g. ``python test/test_serper_key.py``.
"""

collect_ignore = [
    "test.py",
    "test_booking_api.py",
    "test_graph_invoke.py",
    "test_openweather_endpoint.py",
    "test_serpapi_maps.py",
    "test_serper_key.py",
    "test_tripadvisor_key.py",
    "goong/test_autocomplete_endpoint.py",
]
