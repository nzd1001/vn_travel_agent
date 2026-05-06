"""
Live endpoint test for Booking.com tools via RapidAPI.
Requires RAPID_API_KEY in .env. Run manually: python test/test_booking_api.py
"""
import sys
import os

# Force UTF-8 output on Windows to handle Vietnamese characters in API responses
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from ai_travel_agent.tools.booking_tool import (
    BookingSearchLocationsTool,
    BookingSearchHotelsTool,
    BookingHotelDetailsTool,
)


def test_search_locations():
    print("\n=== 1. Search Locations ===")
    tool = BookingSearchLocationsTool()
    result = tool._run(name="Hanoi", locale="en-gb")
    print(result)
    return result


def test_search_hotels(dest_id: str, dest_type: str):
    print("\n=== 2. Search Hotels (v2) ===")
    tool = BookingSearchHotelsTool()
    result = tool._run(
        dest_id=dest_id,
        dest_type=dest_type,
        checkin_date="2026-09-10",
        checkout_date="2026-09-12",
        adults_number=2,
        room_number=1,
        currency="USD",
        order_by="bayesian_review_score",
    )
    print(result)
    return result


def test_hotel_details(hotel_id: int):
    print("\n=== 3. Hotel Details (v2) ===")
    tool = BookingHotelDetailsTool()
    result = tool._run(
        hotel_id=hotel_id,
        checkin_date="2026-09-10",
        checkout_date="2026-09-12",
        currency="USD",
    )
    print(result)


if __name__ == "__main__":
    # Step 1: find Hanoi's dest_id
    loc_result = test_search_locations()

    # Step 2: use a known Hanoi dest_id (-3712072 = Hanoi city)
    # dest_id from step 1: Hanoi city = -3714993
    test_search_hotels(dest_id="-3714993", dest_type="city")

    # Step 3: fetch details for a known Hanoi hotel
    test_hotel_details(hotel_id=1377073)
