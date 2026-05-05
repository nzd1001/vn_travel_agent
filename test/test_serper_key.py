import os
import requests
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

API_KEY = os.getenv("SERPER_API_KEY")

if not API_KEY:
    raise ValueError("SERPER_API_KEY not found in .env file")

# Serper endpoint
url = "https://google.serper.dev/search"

# Test query
payload = {
    "q": "OpenAI ChatGPT",
    "gl": "us",
    "hl": "en"
}

headers = {
    "X-API-KEY": API_KEY,
    "Content-Type": "application/json"
}

try:
    response = requests.post(url, json=payload, headers=headers)

    print(f"Status Code: {response.status_code}")

    if response.status_code == 200:
        data = response.json()
        print("API Key is working ✅")
        print("\nTop result:")
        if "organic" in data and len(data["organic"]) > 0:
            print(data["organic"][0]["title"])
            print(data["organic"][0]["link"])
        else:
            print("No organic results found.")
    else:
        print("API Key might be invalid ❌")
        print(response.text)

except Exception as e:
    print("Error occurred:", str(e))