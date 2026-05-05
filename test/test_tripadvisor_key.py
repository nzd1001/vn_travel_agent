import os
import requests
from dotenv import load_dotenv

load_dotenv()

API_KEY = os.getenv("TRIPADVISOR_API_KEY")

if not API_KEY:
    raise ValueError("TRIPADVISOR_API_KEY not found in .env file")

# TripAdvisor Content API - location search endpoint
url = "https://api.content.tripadvisor.com/api/v1/location/search"

params = {
    "searchQuery": "Bánh đa cua Hải Phòng",
    "language": "en",
    "address":"Hai Phong, Viet Nam",
    "key": API_KEY,
}

headers = {
    "accept": "application/json",
}

try:
    response = requests.get(url, params=params, headers=headers)

    print(f"Status Code: {response.status_code}")
    if response.status_code == 200:
        data = response.json()
        results = data.get("data", [])
        print(results)
        print("API Key is working ✅")
        print(f"\nFound {len(results)} location(s) for 'Hanoi':")
        for loc in results[:3]:
            print(f"  - {loc.get('name')} (ID: {loc.get('location_id')})")
    elif response.status_code == 401:
        print("API Key is invalid or unauthorized ❌")
        print(response.text)
    elif response.status_code == 429:
        print("Rate limit exceeded ⚠️ (key is valid but quota hit)")
    else:
        print(f"Unexpected response ❌")
        print(response.text)

except Exception as e:
    print("Error occurred:", str(e))
