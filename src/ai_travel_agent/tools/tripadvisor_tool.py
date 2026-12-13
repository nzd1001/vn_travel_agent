from typing import Any, Dict, Optional, Type
from urllib import error, parse, request
import json
import os
import unicodedata

from crewai.tools import BaseTool
from dotenv import load_dotenv
from pydantic import BaseModel, Field


class TripAdvisorApiClient:
    """Shared HTTP client for the TripAdvisor Content API."""

    BASE_URL = "https://api.content.tripadvisor.com/api/v1"

    def __init__(self) -> None:
        load_dotenv(override=False)
        self.api_key = os.getenv("TRIPADVISOR_API_KEY", "").strip()

    def _validate_key(self) -> None:
        if not self.api_key:
            raise ValueError(
                "Missing TripAdvisor API key. Set TRIPADVISOR_API_KEY in .env"
            )

    def get_json(self, path: str, params: Dict[str, Any], timeout: int = 20) -> Dict[str, Any]:
        """Send a GET request and return JSON response."""
        self._validate_key()

        clean_params: Dict[str, str] = {
            k: str(v) for k, v in params.items() if v is not None
        }
        clean_params["key"] = self.api_key

        url = f"{self.BASE_URL}/{path}?{parse.urlencode(clean_params)}"
        req = request.Request(url, headers={"accept": "application/json"}, method="GET")

        try:
            with request.urlopen(req, timeout=timeout) as response:
                raw = response.read().decode("utf-8", errors="replace")
        except error.HTTPError as http_err:
            body = http_err.read().decode("utf-8", errors="replace") if hasattr(http_err, "read") else ""
            raise RuntimeError(f"TripAdvisor API HTTP {http_err.code}: {body or str(http_err)}") from http_err
        except error.URLError as url_err:
            raise RuntimeError(f"TripAdvisor API network error: {url_err.reason}") from url_err

        try:
            return json.loads(raw)
        except json.JSONDecodeError as decode_err:
            raise RuntimeError(f"TripAdvisor API returned non-JSON: {raw}") from decode_err


def _strip_diacritics(text: str) -> str:
    """Normalize diacritics for API compatibility (e.g. 'Hải Phòng' -> 'Hai Phong')."""
    text = text.replace("\u0110", "D").replace("\u0111", "d")
    return unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")


# ---------------------------------------------------------------------------
# Tool 1 — Location Search
# ---------------------------------------------------------------------------

class TripAdvisorSearchInput(BaseModel):
    search_query: str = Field(..., description="Text to search for (e.g. 'restaurants in Hanoi')")
    category: Optional[str] = Field(
        default=None,
        description="Filter by category: 'hotels', 'attractions', 'restaurants', or 'geos'",
    )
    address: Optional[str] = Field(
        default=None,
        description="City name without diacritics to narrow results (e.g. 'Hai Phong'). Diacritics are stripped automatically. Only effective when city name is also in search_query.",
    )
    lat_long: Optional[str] = Field(
        default=None,
        description="Bias results near coordinates, e.g. '21.0285,105.8542'",
    )
    language: str = Field(default="vn", description="Response language code (vn = Vietnamese)")
    timeout: int = Field(default=20, description="Request timeout in seconds")


class TripAdvisorSearchTool(BaseTool):
    name: str = "TripAdvisor Location Search"
    description: str = (
        "Search TripAdvisor for hotels, restaurants, or attractions by name or keyword. "
        "Returns location IDs needed for details, reviews, and photos tools."
    )
    args_schema: Type[BaseModel] = TripAdvisorSearchInput

    def _run(
        self,
        search_query: str,
        category: Optional[str] = None,
        address: Optional[str] = None,
        lat_long: Optional[str] = None,
        language: str = "vn",
        timeout: int = 20,
    ) -> str:
        """Search TripAdvisor locations by query; return matching places as text."""
        client = TripAdvisorApiClient()
        data = client.get_json(
            "location/search",
            {
                "searchQuery": search_query,
                "category": category,
                "address": _strip_diacritics(address) if address else None,
                "latLong": lat_long,
                "language": language,
            },
            timeout=timeout,
        )

        results = data.get("data", [])
        lines = [f"Found {len(results)} result(s) for '{search_query}':"]
        for idx, loc in enumerate(results[:10], start=1):
            lines.append(
                f"{idx}. {loc.get('name', '(no name)')} "
                f"(ID: {loc.get('location_id', 'N/A')}) — "
                f"{loc.get('address_obj', {}).get('address_string', '')}"
            )
        lines.append("Raw JSON:")
        lines.append(json.dumps(data, ensure_ascii=False, indent=2))
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# Tool 2 — Location Details
# ---------------------------------------------------------------------------

class TripAdvisorDetailsInput(BaseModel):
    location_id: str = Field(..., description="TripAdvisor location ID from a search result")
    language: str = Field(default="vi", description="Response language code (vi = Vietnamese)")
    timeout: int = Field(default=20, description="Request timeout in seconds")


class TripAdvisorDetailsTool(BaseTool):
    name: str = "TripAdvisor Location Details"
    description: str = (
        "Get detailed information about a hotel, restaurant, or attraction on TripAdvisor, "
        "including rating, price level, hours, address, and web URL."
    )
    args_schema: Type[BaseModel] = TripAdvisorDetailsInput

    def _run(self, location_id: str, language: str = "vi", timeout: int = 20) -> str:
        """Fetch full TripAdvisor details for a location id; return as text."""
        client = TripAdvisorApiClient()
        try:
            data = client.get_json(
                f"location/{location_id}/details",
                {"language": language},
                timeout=timeout,
            )
        except RuntimeError as e:
            if "404" in str(e) or "101" in str(e):
                return (
                    f"ERROR: location_id '{location_id}' not found on TripAdvisor. "
                    "Use TripAdvisor Location Search first to get a valid location_id, "
                    "then retry with the id from the search results."
                )
            raise

        lines = [
            f"Name: {data.get('name', 'N/A')}",
            f"Rating: {data.get('rating', 'N/A')} / 5",
            f"Price Level: {data.get('price_level', 'N/A')}",
            f"Category: {data.get('category', {}).get('localized_name', 'N/A')}",
            f"Address: {data.get('address_obj', {}).get('address_string', 'N/A')}",
            f"Phone: {data.get('phone', 'N/A')}",
            f"Website: {data.get('website', 'N/A')}",
            f"TripAdvisor URL: {data.get('web_url', 'N/A')}",
            f"Description: {data.get('description', 'N/A')}",
            "Raw JSON:",
            json.dumps(data, ensure_ascii=False, indent=2),
        ]
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# Tool 3 — Location Reviews
# ---------------------------------------------------------------------------

class TripAdvisorReviewsInput(BaseModel):
    location_id: str = Field(..., description="TripAdvisor location ID from a search result")
    language: str = Field(default="vi", description="Response language code (vi = Vietnamese)")
    timeout: int = Field(default=20, description="Request timeout in seconds")


class TripAdvisorReviewsTool(BaseTool):
    name: str = "TripAdvisor Location Reviews"
    description: str = (
        "Fetch the most recent traveler reviews for a TripAdvisor location, "
        "including rating, title, and review text."
    )
    args_schema: Type[BaseModel] = TripAdvisorReviewsInput

    def _run(self, location_id: str, language: str = "vi", timeout: int = 20) -> str:
        """Fetch recent TripAdvisor reviews for a location id; return as text."""
        client = TripAdvisorApiClient()
        try:
            data = client.get_json(
                f"location/{location_id}/reviews",
                {"language": language},
                timeout=timeout,
            )
        except RuntimeError as e:
            if "404" in str(e) or "101" in str(e):
                return (
                    f"ERROR: location_id '{location_id}' not found on TripAdvisor. "
                    "Use TripAdvisor Location Search first to get a valid location_id."
                )
            raise

        reviews = data.get("data", [])
        lines = [f"Reviews ({len(reviews)} returned):"]
        for idx, review in enumerate(reviews[:5], start=1):
            lines.append(
                f"{idx}. [{review.get('rating', 'N/A')}/5] {review.get('title', '(no title)')}"
            )
            lines.append(f"   {review.get('text', '')[:300]}")
        lines.append("Raw JSON:")
        lines.append(json.dumps(data, ensure_ascii=False, indent=2))
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# Tool 4 — Location Photos
# ---------------------------------------------------------------------------

class TripAdvisorPhotosInput(BaseModel):
    location_id: str = Field(..., description="TripAdvisor location ID from a search result")
    language: str = Field(default="vi", description="Response language code (vi = Vietnamese)")
    timeout: int = Field(default=20, description="Request timeout in seconds")


class TripAdvisorPhotosTool(BaseTool):
    name: str = "TripAdvisor Location Photos"
    description: str = (
        "Retrieve photo URLs and captions for a TripAdvisor location. "
        "Useful for illustrating attractions, hotels, and restaurants in travel plans."
    )
    args_schema: Type[BaseModel] = TripAdvisorPhotosInput

    def _run(self, location_id: str, language: str = "en", timeout: int = 20) -> str:
        """Fetch TripAdvisor photos for a location id; return photo URLs as text."""
        client = TripAdvisorApiClient()
        try:
            data = client.get_json(
                f"location/{location_id}/photos",
                {"language": language},
                timeout=timeout,
            )
        except RuntimeError as e:
            if "404" in str(e) or "101" in str(e):
                return (
                    f"ERROR: location_id '{location_id}' not found on TripAdvisor. "
                    "Use TripAdvisor Location Search first to get a valid location_id."
                )
            raise

        photos = data.get("data", [])
        lines = [f"Photos ({len(photos)} returned):"]
        for idx, photo in enumerate(photos[:5], start=1):
            images = photo.get("images", {})
            url = (
                images.get("large", {}).get("url")
                or images.get("medium", {}).get("url")
                or images.get("small", {}).get("url")
                or "N/A"
            )
            caption = photo.get("caption", "(no caption)")
            lines.append(f"{idx}. {caption}")
            lines.append(f"   {url}")
        lines.append("Raw JSON:")
        lines.append(json.dumps(data, ensure_ascii=False, indent=2))
        return "\n".join(lines)


__all__ = [
    "TripAdvisorSearchTool",
    "TripAdvisorDetailsTool",
    "TripAdvisorReviewsTool",
    "TripAdvisorPhotosTool",
]