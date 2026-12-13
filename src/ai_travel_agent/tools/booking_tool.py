from typing import Any, Dict, Optional, Type
from urllib import error, parse, request
import json
import os
import unicodedata

from crewai.tools import BaseTool
from dotenv import load_dotenv
from pydantic import BaseModel, Field


def _strip_diacritics(text: str) -> str:
    """Remove Vietnamese and other diacritics for API compatibility (e.g. 'Hà Nội' -> 'Ha Noi')."""
    text = text.replace("Đ", "D").replace("đ", "d")
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")


class BookingApiClient:
    """Shared HTTP client for the Booking.com API via RapidAPI."""

    BASE_URL = "https://booking-com.p.rapidapi.com"
    HOST = "booking-com.p.rapidapi.com"

    def __init__(self) -> None:
        load_dotenv(override=False)
        self.api_key = os.getenv("RAPID_API_KEY", "").strip()

    def _validate_key(self) -> None:
        """Raise if the RapidAPI key is missing."""
        if not self.api_key:
            raise ValueError(
                "Missing RapidAPI key. Set RAPID_API_KEY in .env"
            )

    def get_json(self, path: str, params: Dict[str, Any], timeout: int = 20) -> Dict[str, Any]:
        """Send a GET request and return parsed JSON."""
        self._validate_key()

        clean_params: Dict[str, str] = {
            k: str(v) for k, v in params.items() if v is not None
        }

        url = f"{self.BASE_URL}/{path}?{parse.urlencode(clean_params)}"
        req = request.Request(
            url,
            headers={
                "X-RapidAPI-Key": self.api_key,
                "X-RapidAPI-Host": self.HOST,
                "Accept": "application/json",
                # RapidAPI blocks default Python user-agent on some endpoints
                "User-Agent": "curl/8.0.1",
            },
            method="GET",
        )

        try:
            with request.urlopen(req, timeout=timeout) as response:
                raw = response.read().decode("utf-8", errors="replace")
        except error.HTTPError as http_err:
            body = http_err.read().decode("utf-8", errors="replace") if hasattr(http_err, "read") else ""
            raise RuntimeError(
                f"Booking API HTTP {http_err.code}: {body or str(http_err)}"
            ) from http_err
        except error.URLError as url_err:
            raise RuntimeError(
                f"Booking API network error: {url_err.reason}"
            ) from url_err

        try:
            return json.loads(raw)
        except json.JSONDecodeError as decode_err:
            raise RuntimeError(
                f"Booking API returned non-JSON: {raw}"
            ) from decode_err


# ---------------------------------------------------------------------------
# Tool 1 — Resolve Destination ID
# ---------------------------------------------------------------------------

class BookingSearchLocationsInput(BaseModel):
    name: str = Field(..., description="City, region, or hotel name to search (e.g. 'Hanoi', 'Da Nang')")
    locale: str = Field(default="en-gb", description="Language locale (e.g. 'en-gb', 'vi')")
    timeout: int = Field(default=20, description="Request timeout in seconds")


class BookingSearchLocationsTool(BaseTool):
    name: str = "Booking Search Locations"
    description: str = (
        "Search Booking.com for a destination by name and return dest_id and dest_type values "
        "required for hotel searches. Always call this first before searching for hotels."
    )
    args_schema: Type[BaseModel] = BookingSearchLocationsInput

    def _run(self, name: str, locale: str = "en-gb", timeout: int = 20) -> str:
        """Resolve a city/place name to Booking.com dest_id candidates."""
        client = BookingApiClient()
        data = client.get_json(
            "v1/hotels/locations",
            {"name": _strip_diacritics(name), "locale": locale},
            timeout=timeout,
        )

        results = data if isinstance(data, list) else data.get("data", [])
        lines = [f"Destination search results for '{name}' ({len(results)} found):"]
        for idx, loc in enumerate(results[:8], start=1):
            lines.append(
                f"{idx}. {loc.get('name', '(no name)')} "
                f"— dest_id: {loc.get('dest_id', 'N/A')} "
                f"— dest_type: {loc.get('dest_type', 'N/A')} "
                f"— country: {loc.get('country', 'N/A')}"
            )
        lines.append("Raw JSON:")
        lines.append(json.dumps(results[:8], ensure_ascii=False, indent=2))
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# Tool 2 — Search Hotels (v2)
# ---------------------------------------------------------------------------

class BookingSearchHotelsInput(BaseModel):
    dest_id: str = Field(..., description="Destination ID from Booking Search Locations tool")
    dest_type: str = Field(..., description="Destination type from Booking Search Locations (e.g. 'city', 'region', 'country')")
    checkin_date: str = Field(..., description="Check-in date in YYYY-MM-DD format")
    checkout_date: str = Field(..., description="Check-out date in YYYY-MM-DD format")
    adults_number: int = Field(default=2, description="Number of adult guests")
    room_number: int = Field(default=1, description="Number of rooms")
    locale: str = Field(default="en-gb", description="Language locale (e.g. 'en-gb')")
    currency: str = Field(default="USD", description="Currency code for prices (e.g. 'USD', 'VND')")
    order_by: str = Field(
        default="popularity",
        description=(
            "Sort order — must be one of: 'popularity', 'price', 'distance', "
            "'class_ascending', 'class_descending', 'bayesian_review_score', 'upsort_bh'"
        ),
    )
    units: str = Field(default="metric", description="Unit system: 'metric' or 'imperial'")
    children_number: Optional[int] = Field(default=None, description="Number of children")
    children_ages: Optional[str] = Field(default=None, description="Comma-separated ages of children, e.g. '5,8'")
    categories_filter_ids: Optional[str] = Field(
        default=None,
        description=(
            "Filter IDs. Star rating: 'class::3,class::4'. "
            "Price range (v2): 'price::USD-50-150'. Min: 'price::USD-50-min'. Max: 'price::USD-150-max'."
        ),
    )
    page_number: int = Field(default=0, description="Page number for pagination (starts at 0)")
    timeout: int = Field(default=30, description="Request timeout in seconds")


class BookingSearchHotelsTool(BaseTool):
    name: str = "Booking Search Hotels"
    description: str = (
        "Search Booking.com for available hotels at a destination using the v2 API. "
        "Returns hotel names, prices, ratings, and hotel IDs for further detail lookups. "
        "Requires dest_id and dest_type from the Booking Search Locations tool."
    )
    args_schema: Type[BaseModel] = BookingSearchHotelsInput

    def _run(
        self,
        dest_id: str,
        dest_type: str,
        checkin_date: str,
        checkout_date: str,
        adults_number: int = 2,
        room_number: int = 1,
        locale: str = "en-gb",
        currency: str = "USD",
        order_by: str = "popularity",
        units: str = "metric",
        children_number: Optional[int] = None,
        children_ages: Optional[str] = None,
        categories_filter_ids: Optional[str] = None,
        page_number: int = 0,
        timeout: int = 30,
    ) -> str:
        """Search hotels for a destination and date range; return a text summary."""
        client = BookingApiClient()
        params: dict = {
            "dest_id": dest_id,
            "dest_type": dest_type,
            "checkin_date": checkin_date,
            "checkout_date": checkout_date,
            "adults_number": adults_number,
            "room_number": room_number,
            "locale": locale,
            "filter_by_currency": currency,
            "order_by": order_by,
            "units": units,
            "page_number": page_number,
        }
        if children_number and children_number >= 1:
            params["children_number"] = children_number
        if children_ages:
            params["children_ages"] = children_ages
        if categories_filter_ids:
            params["categories_filter_ids"] = categories_filter_ids
        data = client.get_json("v2/hotels/search", params, timeout=timeout)

        results = data.get("results", [])
        total = data.get("count", len(results))
        lines = [
            f"Hotel search results for dest_id={dest_id} "
            f"({checkin_date} to {checkout_date}), {total} total found, showing {len(results)}:"
        ]
        for idx, hotel in enumerate(results[:10], start=1):
            price_bd = hotel.get("priceBreakdown", {})
            gross = price_bd.get("grossPrice", {})
            price_info = gross.get("value", "N/A")
            lines.append(
                f"{idx}. [{hotel.get('accuratePropertyClass', hotel.get('qualityClass', '?'))} stars] "
                f"{hotel.get('name', '(no name)')} "
                f"— hotel_id: {hotel.get('id', 'N/A')} "
                f"— Score: {hotel.get('reviewScore', 'N/A')} "
                f"({hotel.get('reviewScoreWord', '')}) "
                f"— Price: {price_info} {currency}"
            )
        lines.append("Raw JSON (first 5 hotels):")
        lines.append(json.dumps(results[:5], ensure_ascii=False, indent=2))
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# Tool 3 — Hotel Details (v2)
# ---------------------------------------------------------------------------

class BookingHotelDetailsInput(BaseModel):
    hotel_id: int = Field(..., description="Hotel ID from Booking Search Hotels results")
    checkin_date: str = Field(..., description="Check-in date in YYYY-MM-DD format")
    checkout_date: str = Field(..., description="Check-out date in YYYY-MM-DD format")
    currency: str = Field(default="USD", description="Currency code (e.g. 'USD', 'VND')")
    locale: str = Field(default="en-gb", description="Language locale")
    timeout: int = Field(default=20, description="Request timeout in seconds")


class BookingHotelDetailsTool(BaseTool):
    name: str = "Booking Hotel Details"
    description: str = (
        "Get comprehensive details for a specific Booking.com hotel using the v2 API, "
        "including address, facilities, policies, photos, review score, and room pricing."
    )
    args_schema: Type[BaseModel] = BookingHotelDetailsInput

    def _run(
        self,
        hotel_id: int,
        checkin_date: str,
        checkout_date: str,
        currency: str = "USD",
        locale: str = "en-gb",
        timeout: int = 20,
    ) -> str:
        """Fetch full details for one hotel; return a text summary."""
        client = BookingApiClient()
        data = client.get_json(
            "v2/hotels/details",
            {
                "hotel_id": hotel_id,
                "checkin_date": checkin_date,
                "checkout_date": checkout_date,
                "currency": currency,
                "locale": locale,
            },
            timeout=timeout,
        )

        breakfast = data.get("breakfast_review_score") or {}
        price_bd = data.get("composite_price_breakdown") or {}
        gross = price_bd.get("gross_amount") or {}
        price_val = gross.get("value", "N/A")
        price_cur = gross.get("currency", currency)

        facilities_block = data.get("facilities_block") or {}
        facilities = [f.get("name", "") for f in (facilities_block.get("facilities") or [])[:10]]

        lines = [
            f"Hotel Details (ID: {hotel_id}):",
            f"Name: {data.get('hotel_name', 'N/A')}",
            f"Address: {data.get('hotel_address_line', data.get('address', 'N/A'))}, {data.get('city', 'N/A')}, {data.get('country_trans', 'N/A')}",
            f"District: {data.get('district', 'N/A')}",
            f"Review Count: {data.get('review_nr', 'N/A')}",
            f"Breakfast Score: {breakfast.get('review_score', 'N/A')} ({breakfast.get('review_score_word', 'N/A')})",
            f"Includes Breakfast: {'Yes' if data.get('hotel_include_breakfast') else 'No'}",
            f"Total Price ({checkin_date} to {checkout_date}): {price_val} {price_cur}",
            f"Distance to City Center: {data.get('distance_to_cc', 'N/A')} km",
            f"Facilities: {', '.join(facilities) if facilities else 'N/A'}",
            f"URL: {data.get('url', 'N/A')}",
            "Raw JSON:",
            json.dumps(data, ensure_ascii=False, indent=2),
        ]
        return "\n".join(lines)


__all__ = [
    "BookingSearchLocationsTool",
    "BookingSearchHotelsTool",
    "BookingHotelDetailsTool",
]
