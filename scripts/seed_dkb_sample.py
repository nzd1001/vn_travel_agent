"""
Seed DKB with sample data for development/testing.
No real API calls — static curated data for top Vietnamese destinations.
Run: uv run python scripts/seed_dkb_sample.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "src"))

from dotenv import load_dotenv
load_dotenv()

from ai_travel_agent.db.dkb_store import DKBStore

SAMPLE_DATA = {
    "Ha Noi": {
        "cuisine": {
            "top_dishes": [
                {"name": "Phở Bò", "description": "Iconic beef noodle soup with rich bone broth, rice noodles, fresh herbs", "best_areas": ["Hoàn Kiếm", "Ba Đình", "Old Quarter"]},
                {"name": "Bún Chả", "description": "Grilled pork patties served with vermicelli, fresh herbs, dipping sauce", "best_areas": ["Old Quarter", "Hoàn Kiếm"]},
                {"name": "Bánh Mì", "description": "Vietnamese baguette sandwich with various fillings", "best_areas": ["Everywhere"]},
                {"name": "Chả Cá Lã Vọng", "description": "Turmeric-marinated fish grilled at table with dill and spring onions", "best_areas": ["Hoàn Kiếm — Chả Cá street"]},
                {"name": "Bún Riêu", "description": "Crab and tomato noodle soup, tangy and rich", "best_areas": ["Old Quarter"]},
                {"name": "Bánh Cuốn", "description": "Steamed rice rolls filled with minced pork and mushrooms", "best_areas": ["Hoàn Kiếm", "Old Quarter"]},
            ],
            "food_culture": "Ha Noi street food is best eaten early morning or lunch. Locals sit on tiny plastic stools. Dinner spots open around 5pm.",
            "vegetarian_options": "Limited but available — Buddhist restaurants near temples, modern cafes in Tay Ho.",
        },
        "attractions": {
            "must_see": [
                {"name": "Hoan Kiem Lake & Ngoc Son Temple", "category": "landmark", "duration_hours": 1.5, "entry_fee": "free", "best_time": "early morning"},
                {"name": "Ho Chi Minh Mausoleum", "category": "historical", "duration_hours": 2, "entry_fee": "free", "best_time": "morning", "note": "closed Mon/Fri"},
                {"name": "Temple of Literature", "category": "historical", "duration_hours": 1.5, "entry_fee": "30000 VND", "best_time": "morning"},
                {"name": "Hoan Kiem Old Quarter", "category": "neighborhood", "duration_hours": 3, "entry_fee": "free", "best_time": "evening"},
                {"name": "Vietnam Museum of Ethnology", "category": "museum", "duration_hours": 2.5, "entry_fee": "40000 VND", "best_time": "morning"},
                {"name": "West Lake (Ho Tay)", "category": "nature", "duration_hours": 2, "entry_fee": "free", "best_time": "sunset"},
            ],
            "day_trips": ["Ha Long Bay (3h drive)", "Ninh Binh (2h drive)", "Sapa (overnight train)"],
        },
        "tips": {
            "best_areas_to_stay": "Old Quarter for atmosphere and walkability; Hoan Kiem for central location; Tay Ho for quieter upscale vibe",
            "transport": "Grab app for taxis/bikes, xe om (motorbike taxis) for short trips, walking in Old Quarter",
            "weather_note": "Spring (Mar-Apr) and autumn (Sep-Nov) are best. Summer is hot and rainy. Winter (Dec-Feb) can be cold and drizzly.",
            "local_tips": [
                "Negotiate xe om prices before getting on",
                "Traffic is chaotic — walk slowly and steadily across roads",
                "Friday night Old Quarter streets close to traffic — pedestrian zone",
                "Most museums closed on Monday",
            ],
        },
        "transport": {
            "airport": "Noi Bai International (HAN) — 45 min from city center",
            "airport_options": [
                {"type": "Grab car", "cost": "~200,000-250,000 VND", "duration": "40-50 min"},
                {"type": "Bus 86", "cost": "~45,000 VND", "duration": "60-90 min"},
                {"type": "Taxi meter", "cost": "~250,000-350,000 VND", "duration": "40-50 min"},
            ],
            "city_transport": ["Grab app (ride-hailing)", "Hanoi Metro Line 2A (limited coverage)", "Xe om (motorbike taxi)", "Walk (Old Quarter)"],
            "to_other_cities": [
                {"destination": "Ho Chi Minh City", "options": ["Flight 2h", "Train 30h+ sleeper"]},
                {"destination": "Da Nang", "options": ["Flight 1.5h", "Train 14-16h sleeper"]},
            ],
        },
        "weather_patterns": {
            "seasons": [
                {"name": "Spring", "months": "Feb-Apr", "temp_c": "18-24", "conditions": "Mild, drizzly, misty. Best for sightseeing."},
                {"name": "Summer", "months": "May-Aug", "temp_c": "30-38", "conditions": "Hot, humid, afternoon thunderstorms. Peak tourist season."},
                {"name": "Autumn", "months": "Sep-Nov", "temp_c": "22-28", "conditions": "Cool, dry, sunny. Best weather overall."},
                {"name": "Winter", "months": "Dec-Jan", "temp_c": "12-18", "conditions": "Cold (by VN standards), drizzly, grey. Bring layers."},
            ],
            "best_months": ["October", "November", "March", "April"],
        },
    },

    "Da Nang": {
        "cuisine": {
            "top_dishes": [
                {"name": "Bánh Xèo", "description": "Sizzling crispy crepe filled with shrimp, pork, bean sprouts — Da Nang style is smaller than southern version", "best_areas": ["Hai Chau district"]},
                {"name": "Mì Quảng", "description": "Turmeric noodles with pork/shrimp, peanuts, rice crackers — Central Vietnam signature dish", "best_areas": ["Everywhere"]},
                {"name": "Bún Mắm Nêm", "description": "Thick noodles with fermented fish dipping sauce — very local, strong flavor", "best_areas": ["Local markets"]},
                {"name": "Bánh Tráng Cuốn Thịt Heo", "description": "Rice paper rolls with boiled pork, vegetables — Da Nang specialty", "best_areas": ["Hai Chau", "Thanh Khe"]},
                {"name": "Cơm Gà Hội An", "description": "Hoi An chicken rice — popular day trip dish, also available in Da Nang", "best_areas": ["Tourist restaurants"]},
            ],
            "food_culture": "Da Nang has both beach resort dining and authentic local street food. Han Market area has cheap local food. My Khe beach strip has seafood restaurants.",
        },
        "attractions": {
            "must_see": [
                {"name": "My Khe Beach", "category": "beach", "duration_hours": 3, "entry_fee": "free", "best_time": "morning"},
                {"name": "Marble Mountains (Ngu Hanh Son)", "category": "nature/historical", "duration_hours": 3, "entry_fee": "40000 VND", "best_time": "morning (cooler)"},
                {"name": "Dragon Bridge", "category": "landmark", "duration_hours": 0.5, "entry_fee": "free", "best_time": "night (Sat/Sun fire breathing 9pm)"},
                {"name": "Ba Na Hills", "category": "theme park/nature", "duration_hours": 6, "entry_fee": "~750000 VND incl cable car", "best_time": "full day"},
                {"name": "Son Tra Peninsula", "category": "nature", "duration_hours": 3, "entry_fee": "free", "best_time": "morning"},
                {"name": "Han Market", "category": "local culture", "duration_hours": 1.5, "entry_fee": "free", "best_time": "morning"},
            ],
            "day_trips": ["Hoi An Ancient Town (30 min drive)", "Hue Imperial City (2.5h drive)", "My Son Sanctuary (1.5h drive)"],
        },
        "tips": {
            "best_areas_to_stay": "My Khe beach strip for beach access; city center (Hai Chau) for local life; Non Nuoc beach for quieter luxury",
            "transport": "Grab app essential, motorbike rental available (~150,000 VND/day), some hotels offer free bikes",
            "weather_note": "Da Nang has different seasons than Hanoi. Dry season May-Aug is beach season. Oct-Nov has typhoon risk and rain.",
            "local_tips": [
                "My Khe beach has strong rip currents — swim between flags",
                "Ba Na Hills gets crowded on weekends — go weekday",
                "Hoi An day trip is essential — only 30 min away",
                "Dragon Bridge fire show only Sat/Sun 9pm",
            ],
        },
        "transport": {
            "airport": "Da Nang International (DAD) — 10 min from city center",
            "airport_options": [
                {"type": "Grab car", "cost": "~60,000-100,000 VND", "duration": "10-15 min"},
                {"type": "Taxi meter", "cost": "~80,000-120,000 VND", "duration": "10-15 min"},
            ],
            "city_transport": ["Grab app", "Motorbike rental", "Bicycle rental (flat city)"],
            "to_other_cities": [
                {"destination": "Hoi An", "options": ["Grab car 30 min", "Local bus 1h"]},
                {"destination": "Hue", "options": ["Grab car 2.5h", "Train 2.5h"]},
            ],
        },
        "weather_patterns": {
            "seasons": [
                {"name": "Dry/Beach season", "months": "May-Aug", "temp_c": "28-35", "conditions": "Hot, sunny, great for beach. Peak tourist season."},
                {"name": "Rainy season", "months": "Sep-Dec", "temp_c": "22-28", "conditions": "Heavy rain, typhoon risk Oct-Nov. Some flooding."},
                {"name": "Cool dry", "months": "Jan-Apr", "temp_c": "20-28", "conditions": "Warm days, cooler evenings. Less crowded, lower prices."},
            ],
            "best_months": ["March", "April", "May", "June"],
        },
    },

    "Ho Chi Minh": {
        "cuisine": {
            "top_dishes": [
                {"name": "Bánh Mì", "description": "Southern-style bánh mì — more fillings, richer than northern version", "best_areas": ["Everywhere — Huỳnh Hoa is famous"]},
                {"name": "Hủ Tiếu", "description": "Clear pork/seafood noodle soup — HCMC signature breakfast dish", "best_areas": ["District 5, District 11 (Chinatown)"]},
                {"name": "Cơm Tấm", "description": "Broken rice with grilled pork, egg, pickled vegetables — HCMC staple", "best_areas": ["Everywhere, especially District 3"]},
                {"name": "Bánh Xèo", "description": "Large sizzling crepe — Southern style, bigger than Da Nang version", "best_areas": ["District 3, District 1"]},
                {"name": "Gỏi Cuốn", "description": "Fresh spring rolls with shrimp, pork, herbs — light and healthy", "best_areas": ["District 1, tourist areas"]},
                {"name": "Lẩu (Hot Pot)", "description": "Communal hot pot — many regional styles available", "best_areas": ["District 3, District 7"]},
            ],
            "food_culture": "HCMC food scene is enormous — from Michelin-starred to $1 street food. Ben Thanh Market area for tourists; Districts 3, 10 for local food.",
            "vegetarian_options": "Many Buddhist restaurants especially around pagodas. Extensive vegetarian menu on 1st and 15th lunar calendar days.",
        },
        "attractions": {
            "must_see": [
                {"name": "Ben Thanh Market", "category": "market", "duration_hours": 2, "entry_fee": "free", "best_time": "morning"},
                {"name": "War Remnants Museum", "category": "museum", "duration_hours": 2, "entry_fee": "40000 VND", "best_time": "morning"},
                {"name": "Reunification Palace", "category": "historical", "duration_hours": 1.5, "entry_fee": "40000 VND", "best_time": "morning"},
                {"name": "Notre-Dame Cathedral & Central Post Office", "category": "landmark", "duration_hours": 1, "entry_fee": "free", "best_time": "anytime"},
                {"name": "Bui Vien Walking Street", "category": "nightlife", "duration_hours": 2, "entry_fee": "free", "best_time": "evening/night"},
                {"name": "Cu Chi Tunnels", "category": "historical", "duration_hours": 4, "entry_fee": "110000 VND", "best_time": "morning (full day trip)"},
            ],
            "day_trips": ["Cu Chi Tunnels (1.5h drive)", "Mekong Delta (2h drive)", "Vung Tau beach (2h drive)"],
        },
        "tips": {
            "best_areas_to_stay": "District 1 for tourists/central; District 3 for local vibe; Thao Dien (District 2) for expat/upscale",
            "transport": "Grab essential — regular taxis often overcharge tourists. Xe om for short trips. Avoid rush hour 7-9am and 5-7pm.",
            "weather_note": "HCMC has 2 seasons only: dry (Nov-Apr) and wet (May-Oct). Always hot (28-35°C). Wet season has daily afternoon downpours.",
            "local_tips": [
                "Use Grab app exclusively — avoid unmarked taxis",
                "Crossing roads: walk slowly, steadily, don't stop suddenly",
                "Ben Thanh area is tourist-priced — eat 1-2 blocks away",
                "Most attractions clustered in District 1 — very walkable",
            ],
        },
        "transport": {
            "airport": "Tan Son Nhat International (SGN) — 30-45 min from District 1",
            "airport_options": [
                {"type": "Grab car", "cost": "~150,000-200,000 VND", "duration": "30-45 min"},
                {"type": "Bus 109", "cost": "~20,000 VND", "duration": "60-90 min"},
                {"type": "Taxi meter", "cost": "~200,000-300,000 VND", "duration": "30-45 min"},
            ],
            "city_transport": ["Grab app (essential)", "Metro Line 1 (Ben Thanh-Suoi Tien, limited)", "Xe om", "Walking in D1"],
            "to_other_cities": [
                {"destination": "Ha Noi", "options": ["Flight 2h", "Train 30h+ sleeper"]},
                {"destination": "Da Nang", "options": ["Flight 1.5h", "Train 17-18h sleeper"]},
            ],
        },
        "weather_patterns": {
            "seasons": [
                {"name": "Dry season", "months": "Nov-Apr", "temp_c": "25-35", "conditions": "Hot, sunny, humid. Best time to visit."},
                {"name": "Wet season", "months": "May-Oct", "temp_c": "26-33", "conditions": "Hot, daily afternoon rain 1-3h. City sometimes floods. Still very active."},
            ],
            "best_months": ["December", "January", "February", "March"],
        },
    },
}


def seed():
    store = DKBStore()
    total = 0

    for destination, categories in SAMPLE_DATA.items():
        for category, content in categories.items():
            print(f"  Seeding {destination} / {category}...", end=" ")
            store.write(
                destination=destination,
                category=category,
                content=content,
                source="gpt4o",  # sample data = curated, treat as gpt4o source
            )
            print("OK")
            total += 1

    print(f"\nSeeded {total} entries across {len(SAMPLE_DATA)} destinations.")
    print("Note: embeddings skipped (no OpenAI call). Run real seed script for vector search.")


if __name__ == "__main__":
    print("Seeding DKB with sample data...")
    seed()
    print("Done.")
