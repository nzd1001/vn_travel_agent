"""Quick test: SerpAPI Google Maps search for 'Bún bò Huế Hà Nội'"""

import os
import sys
import requests
from dotenv import load_dotenv

sys.stdout.reconfigure(encoding="utf-8")

load_dotenv()

SERPAPI_KEY = os.getenv("SERPAPI_KEY")

params = {
    "engine": "google_maps",
    "q": "Bún bò Huế Hà Nội",
    "hl": "vi",
    "gl": "vn",
    "type": "search",
    "api_key": SERPAPI_KEY,
}

resp = requests.get("https://serpapi.com/search", params=params, timeout=15)
resp.raise_for_status()
data = resp.json()

results = data.get("local_results", [])

if not results:
    print("No results found.")
else:
    print(f"Found {len(results)} places:\n")
    for i, place in enumerate(results, 1):
        name = place.get("title", "N/A")
        rating = place.get("rating", "—")
        reviews = place.get("reviews", "—")
        address = place.get("address", "—")
        website = place.get("website", "—")
        thumbnail = place.get("thumbnail", "—")
        maps_url = f"https://www.google.com/maps/place/?q=place_id:{place.get('place_id', '')}"
        print(f"{i}. {name}")
        print(f"   Rating   : {rating} ({reviews} reviews)")
        print(f"   Address  : {address}")
        print(f"   Website  : {website}")
        print(f"   Maps     : {maps_url}")
        print(f"   Thumbnail: {thumbnail}")
        print()
