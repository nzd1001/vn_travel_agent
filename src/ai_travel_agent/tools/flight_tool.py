"""
Flight search tool for CrewAI agents.
Uses Booking.com Flights API via RapidAPI (same key as booking_tool.py).

Airport/city codes use format: "SGN.AIRPORT", "HAN.AIRPORT", "NYC.CITY"
"""
from typing import Any, Dict, List, Optional, Type
from urllib import error, parse, request
import json
import os

from crewai.tools import BaseTool
from dotenv import load_dotenv
from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Shared API client
# ---------------------------------------------------------------------------

class FlightApiClient:
    """HTTP client for Booking.com Flights API via RapidAPI."""

    BASE_URL = "https://booking-com.p.rapidapi.com"
    HOST = "booking-com.p.rapidapi.com"

    def __init__(self) -> None:
        load_dotenv(override=False)
        self.api_key = os.getenv("RAPID_API_KEY", "").strip()

    def _validate_key(self) -> None:
        if not self.api_key:
            raise ValueError("Missing RapidAPI key. Set RAPID_API_KEY in .env")

    def get_json(self, path: str, params: Dict[str, Any], timeout: int = 30) -> Dict[str, Any]:
        self._validate_key()
        clean_params: Dict[str, str] = {
            k: str(v) for k, v in params.items() if v is not None
        }
        url = f"{self.BASE_URL}/{path}?{parse.urlencode(clean_params)}"
        req = request.Request(
            url,
            headers={
                "x-rapidapi-key": self.api_key,
                "x-rapidapi-host": self.HOST,
                "Accept": "application/json",
                "User-Agent": "curl/8.0.1",
            },
            method="GET",
        )
        try:
            with request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
        except error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace") if hasattr(e, "read") else ""
            raise RuntimeError(f"Flights API HTTP {e.code}: {body or str(e)}") from e
        except error.URLError as e:
            raise RuntimeError(f"Flights API network error: {e.reason}") from e

        try:
            return json.loads(raw)
        except json.JSONDecodeError as e:
            raise RuntimeError(f"Flights API returned non-JSON: {raw[:500]}") from e


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _price_val(price_obj: Dict) -> float:
    """Convert {units, nanos} price object to float."""
    return price_obj.get("units", 0) + price_obj.get("nanos", 0) / 1_000_000_000


def _fmt_duration(seconds: int) -> str:
    """Format seconds as 'Xh Ym'."""
    h, m = divmod(seconds // 60, 60)
    return f"{h}h {m}m"


def _summarise_offer(offer: Dict, currency: str) -> str:
    """Build a human-readable summary line for one flight offer."""
    price_bd = offer.get("priceBreakdown", {})
    total = price_bd.get("total", {})
    price = _price_val(total)
    currency_code = total.get("currencyCode", currency)

    lines: List[str] = []
    for seg_idx, seg in enumerate(offer.get("segments", []), start=1):
        dep_ap = seg.get("departureAirport", {})
        arr_ap = seg.get("arrivalAirport", {})
        dep_time = seg.get("departureTime", "")[:16].replace("T", " ")
        arr_time = seg.get("arrivalTime", "")[:16].replace("T", " ")
        duration = _fmt_duration(seg.get("totalTime", 0))

        legs = seg.get("legs", [])
        stops = len(legs) - 1
        stop_label = "non-stop" if stops == 0 else f"{stops} stop(s)"

        # Collect unique carriers with logos
        carriers: List[str] = []
        carrier_logos: Dict[str, str] = {}  # name -> logo_url
        for leg in legs:
            for cd in leg.get("carriersData", []):
                name = cd.get("name", "")
                logo = cd.get("logo", "")
                if name and name not in carriers:
                    carriers.append(name)
                if name and logo and name not in carrier_logos:
                    carrier_logos[name] = logo

        # Flight numbers
        flight_nums = []
        for leg in legs:
            fi = leg.get("flightInfo", {})
            ci = fi.get("carrierInfo", {})
            mc = ci.get("marketingCarrier", "")
            fn = fi.get("flightNumber", "")
            if mc and fn:
                flight_nums.append(f"{mc}{fn}")

        seg_label = f"Segment {seg_idx}" if len(offer.get("segments", [])) > 1 else "Flight"
        lines.append(
            f"  {seg_label}: {dep_ap.get('cityName', dep_ap.get('code', '?'))} ({dep_ap.get('code', '?')}) "
            f"-> {arr_ap.get('cityName', arr_ap.get('code', '?'))} ({arr_ap.get('code', '?')}) "
            f"| Dep: {dep_time} | Arr: {arr_time} | Duration: {duration} | {stop_label} "
            f"| Airlines: {', '.join(carriers) or 'N/A'} "
            f"| Flights: {', '.join(flight_nums) or 'N/A'}"
        )
        # Embed logo URLs in a machine-readable line the agent can copy to markdown
        for name, logo_url in carrier_logos.items():
            lines.append(f"  logo:{name}={logo_url}")

    # Booking deep-link — try common field names from Booking.com API
    # Debug: print top-level offer keys on first call to discover correct field name
    booking_url = (
        offer.get("shareableUrl")
        or offer.get("deepLink")
        or offer.get("bookingUrl")
        or offer.get("url")
        or ""
    )
    # Uncomment to discover URL field name from live API:
    # import sys; print("OFFER KEYS:", list(offer.keys()), file=sys.stderr, flush=True)

    price_line = f"  Price (total): {price:.2f} {currency_code}"
    luggage_info = []
    for seg in offer.get("includedProductsBySegment", []):
        for tp in seg:
            for prod in tp.get("travellerProducts", []):
                for p in prod.get("products", []):
                    if p.get("productType") == "CHECKED_BAGGAGE":
                        details = p.get("product", {})
                        luggage_info.append(
                            f"{details.get('maxWeightPerPiece', '?')}kg checked bag x{details.get('luggageAllowance', {}).get('maxPiece', 1)}"
                        )
                        break

    if luggage_info:
        price_line += f" | Luggage: {luggage_info[0]}"

    if booking_url:
        lines.append(f"  book:{booking_url}")

    return "\n".join(lines + [price_line])


# ---------------------------------------------------------------------------
# Tool 1 — Search Flights
# ---------------------------------------------------------------------------

class FlightSearchInput(BaseModel):
    from_code: str = Field(
        ...,
        description=(
            "Origin airport/city code in format 'IATA.TYPE', e.g. 'SGN.AIRPORT', 'HAN.AIRPORT', "
            "'NYC.CITY', 'BKK.AIRPORT'. Use AIRPORT for specific airport, CITY for any airport in city."
        ),
    )
    to_code: str = Field(
        ...,
        description="Destination airport/city code, same format as from_code.",
    )
    depart_date: str = Field(..., description="Departure date in YYYY-MM-DD format.")
    adults: int = Field(default=1, description="Number of adult passengers (age 12+).")
    flight_type: str = Field(
        default="ONEWAY",
        description="Trip type: 'ONEWAY' or 'ROUNDTRIP'.",
    )
    return_date: Optional[str] = Field(
        default=None,
        description="Return date in YYYY-MM-DD format. Required if flight_type is ROUNDTRIP.",
    )
    cabin_class: str = Field(
        default="ECONOMY",
        description="Cabin class: 'ECONOMY', 'PREMIUM_ECONOMY', 'BUSINESS', or 'FIRST'.",
    )
    order_by: str = Field(
        default="BEST",
        description="Sort order: 'BEST', 'CHEAPEST', or 'FASTEST'.",
    )
    currency: str = Field(default="USD", description="Currency code, e.g. 'USD', 'VND', 'EUR'.")
    locale: str = Field(default="en-gb", description="Language locale, e.g. 'en-gb', 'vi'.")
    children_ages: Optional[str] = Field(
        default=None,
        description="Comma-separated ages of children, e.g. '5,8'. Omit if no children.",
    )
    page_number: int = Field(default=0, description="Page number for pagination (starts at 0).")
    timeout: int = Field(default=30, description="Request timeout in seconds.")


class FlightSearchTool(BaseTool):
    name: str = "Flight Search"
    description: str = (
        "Search for available flights between two airports/cities using Booking.com. "
        "Returns top flight options with airline, departure/arrival times, duration, stops, "
        "price, and included luggage. Supports one-way and round-trip. "
        "Use airport codes like 'SGN.AIRPORT' (Ho Chi Minh City), 'HAN.AIRPORT' (Hanoi), "
        "'DAD.AIRPORT' (Da Nang), 'BKK.AIRPORT' (Bangkok), 'SIN.AIRPORT' (Singapore). "
        "Always call this to research flight options before building an itinerary."
    )
    args_schema: Type[BaseModel] = FlightSearchInput

    def _run(
        self,
        from_code: str,
        to_code: str,
        depart_date: str,
        adults: int = 1,
        flight_type: str = "ONEWAY",
        return_date: Optional[str] = None,
        cabin_class: str = "ECONOMY",
        order_by: str = "BEST",
        currency: str = "USD",
        locale: str = "en-gb",
        children_ages: Optional[str] = None,
        page_number: int = 0,
        timeout: int = 30,
    ) -> str:
        if flight_type == "ROUNDTRIP" and not return_date:
            return "Error: return_date is required for ROUNDTRIP flights."

        client = FlightApiClient()
        params: Dict[str, Any] = {
            "from_code": from_code,
            "to_code": to_code,
            "depart_date": depart_date,
            "adults": adults,
            "flight_type": flight_type,
            "cabin_class": cabin_class,
            "order_by": order_by,
            "currency": currency,
            "locale": locale,
            "page_number": page_number,
        }
        if return_date:
            params["return_date"] = return_date
        if children_ages:
            params["children_ages"] = children_ages

        data = client.get_json("v1/flights/search", params, timeout=timeout)

        offers = data.get("flightOffers", [])
        agg = data.get("aggregation", {})
        total_count = agg.get("totalCount", len(offers))

        if not offers:
            return (
                f"NO_FLIGHTS_FOUND: {from_code} -> {to_code} on {depart_date}. "
                "This typically means the two locations are too close for air travel "
                "(e.g. Hai Phong <-> Hanoi, Hue <-> Da Nang) or no scheduled service exists. "
                "Ground transport (bus, train, taxi) is likely the appropriate option. "
                "Do NOT retry with different codes — report no flight needed."
            )

        lines = [
            f"Flights {from_code} -> {to_code} | {depart_date}"
            + (f" -> {return_date}" if return_date else "")
            + f" | {flight_type} | {cabin_class} | {adults} adult(s) | {total_count} total results",
            "",
        ]

        for idx, offer in enumerate(offers[:5], start=1):
            lines.append(f"\n#{idx}")
            lines.append(_summarise_offer(offer, currency))

        return "\n".join(lines)


__all__ = ["FlightSearchTool"]
