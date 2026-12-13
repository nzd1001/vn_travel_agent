from typing import Any, Dict, Optional, Type
from urllib import error, parse, request
import json
import os

from crewai.tools import BaseTool
from dotenv import load_dotenv
from pydantic import BaseModel, Field


class GoongApiClient:
    """Shared HTTP client for Goong APIs."""

    BASE_URL = "https://rsapi.goong.io/v2"

    def __init__(self) -> None:
        load_dotenv(override=False)
        self.api_key = (
            os.getenv("GOONG_KEY", "").strip()
            or os.getenv("GOONG_API_KEY", "").strip()
            or os.getenv("goong_api_key", "").strip()
        )

    def _validate_key(self) -> None:
        if not self.api_key:
            raise ValueError(
                "Missing Goong API key. Set GOONG_KEY (or GOONG_API_KEY/goong_api_key) in .env"
            )

    def get_json(self, path: str, params: Dict[str, Any], timeout: int = 20) -> Dict[str, Any]:
        """Send a GET request and return JSON response."""
        self._validate_key()

        clean_params: Dict[str, str] = {}
        for key, value in params.items():
            if value is None:
                continue
            if isinstance(value, bool):
                clean_params[key] = "true" if value else "false"
            else:
                clean_params[key] = str(value)

        clean_params["api_key"] = self.api_key
        url = f"{self.BASE_URL}{path}?{parse.urlencode(clean_params)}"

        req = request.Request(
            url,
            headers={
                # Goong may reject default urllib user-agent with 403/1010.
                "User-Agent": "curl/8.0.1",
                "Accept": "*/*",
            },
            method="GET",
        )

        try:
            with request.urlopen(req, timeout=timeout) as response:
                raw = response.read().decode("utf-8", errors="replace")
        except error.HTTPError as http_err:
            body = http_err.read().decode("utf-8", errors="replace") if hasattr(http_err, "read") else ""
            raise RuntimeError(f"Goong API HTTP {http_err.code}: {body or str(http_err)}") from http_err
        except error.URLError as url_err:
            raise RuntimeError(f"Goong API network error: {url_err.reason}") from url_err

        try:
            return json.loads(raw)
        except json.JSONDecodeError as decode_err:
            raise RuntimeError(f"Goong API returned non-JSON response: {raw}") from decode_err


class GoongAutocompleteInput(BaseModel):
    input_text: str = Field(..., description="Search text for place autocomplete")
    location: Optional[str] = Field(default=None, description="Preferred lat,lng location")
    limit: int = Field(default=5, description="Maximum number of predictions")
    radius: float = Field(default=50.0, description="Search radius in km")
    more_compound: bool = Field(default=False, description="Return additional administrative fields")
    has_deprecated_administrative_unit: bool = Field(
        default=False,
        description="Include deprecated administrative information",
    )
    origin: Optional[str] = Field(
        default=None,
        description="Origin lat,lng for distance-based sorting (adds distance_meters)",
    )
    timeout: int = Field(default=20, description="Request timeout in seconds")


class GoongAutocompleteTool(BaseTool):
    name: str = "Goong Place Autocomplete"
    description: str = "Get place suggestions from Goong autocomplete endpoint"
    args_schema: Type[BaseModel] = GoongAutocompleteInput

    def _run(
        self,
        input_text: str,
        location: Optional[str] = None,
        limit: int = 5,
        radius: float = 50.0,
        more_compound: bool = False,
        has_deprecated_administrative_unit: bool = False,
        origin: Optional[str] = None,
        timeout: int = 20,
    ) -> str:
        """Autocomplete place predictions for a partial query via Goong."""
        client = GoongApiClient()
        data = client.get_json(
            "/place/autocomplete",
            {
                "input": input_text,
                "location": location,
                "limit": limit,
                "radius": radius,
                "more_compound": more_compound,
                "has_deprecated_administrative_unit": has_deprecated_administrative_unit,
                "origin": origin,
            },
            timeout=timeout,
        )

        predictions = data.get("predictions", [])
        lines = [
            f"Status: {data.get('status', 'UNKNOWN')}",
            f"Predictions: {len(predictions)}",
        ]

        for idx, item in enumerate(predictions[:5], start=1):
            lines.append(f"{idx}. {item.get('description', '(no description)')}")
            lines.append(f"   place_id: {item.get('place_id', '(no place_id)')}")

        lines.append("Raw JSON:")
        lines.append(json.dumps(data, ensure_ascii=False, indent=2))
        return "\n".join(lines)


class GoongGeocodeInput(BaseModel):
    address: str = Field(..., description="Address text to geocode")
    has_deprecated_administrative_unit: bool = Field(
        default=False,
        description="Include deprecated administrative information",
    )
    timeout: int = Field(default=20, description="Request timeout in seconds")


class GoongGeocodeTool(BaseTool):
    name: str = "Goong Forward Geocode"
    description: str = "Convert address text to place data and lat/lng using Goong geocode"
    args_schema: Type[BaseModel] = GoongGeocodeInput

    def _run(
        self,
        address: str,
        has_deprecated_administrative_unit: bool = False,
        timeout: int = 20,
    ) -> str:
        """Forward-geocode an address to coordinates via Goong."""
        client = GoongApiClient()
        data = client.get_json(
            "/geocode",
            {
                "address": address,
                "has_deprecated_administrative_unit": has_deprecated_administrative_unit,
            },
            timeout=timeout,
        )

        results = data.get("results", [])
        lines = [
            f"Status: {data.get('status', 'UNKNOWN')}",
            f"Results: {len(results)}",
        ]

        if results:
            first = results[0]
            location = first.get("geometry", {}).get("location", {})
            compound = first.get("compound", {})
            lines.append(f"Top result: {first.get('formatted_address', '(no address)')}")
            lines.append(f"Lat/Lng: {location.get('lat', 'N/A')}, {location.get('lng', 'N/A')}")
            lines.append(f"Province: {compound.get('province', 'N/A')}")
            lines.append(f"District: {compound.get('district', 'N/A')}")
            lines.append(f"Place ID: {first.get('place_id', '(no place_id)')}")

        lines.append("Raw JSON:")
        lines.append(json.dumps(data, ensure_ascii=False, indent=2))
        return "\n".join(lines)


class GoongReverseGeocodeInput(BaseModel):
    latlng: str = Field(..., description="Latitude,longitude coordinates")
    limit: int = Field(default=5, description="Maximum number of results")
    has_deprecated_administrative_unit: bool = Field(
        default=False,
        description="Include deprecated administrative information",
    )
    has_vnid: bool = Field(default=False, description="Include Vietnam administrative ID fields")
    timeout: int = Field(default=20, description="Request timeout in seconds")


class GoongReverseGeocodeTool(BaseTool):
    name: str = "Goong Reverse Geocode"
    description: str = "Convert coordinates to formatted addresses using Goong geocode"
    args_schema: Type[BaseModel] = GoongReverseGeocodeInput

    def _run(
        self,
        latlng: str,
        limit: int = 5,
        has_deprecated_administrative_unit: bool = False,
        has_vnid: bool = False,
        timeout: int = 20,
    ) -> str:
        """Reverse-geocode coordinates to an address via Goong."""
        client = GoongApiClient()
        data = client.get_json(
            "/geocode",
            {
                "latlng": latlng,
                "limit": limit,
                "has_deprecated_administrative_unit": has_deprecated_administrative_unit,
                "has_vnid": has_vnid,
            },
            timeout=timeout,
        )

        results = data.get("results", [])
        lines = [
            f"Status: {data.get('status', 'UNKNOWN')}",
            f"Results: {len(results)}",
        ]

        for idx, item in enumerate(results[:5], start=1):
            lines.append(f"{idx}. {item.get('formatted_address', '(no address)')}")
            lines.append(f"   place_id: {item.get('place_id', '(no place_id)')}")

        lines.append("Raw JSON:")
        lines.append(json.dumps(data, ensure_ascii=False, indent=2))
        return "\n".join(lines)


class GoongPlaceDetailInput(BaseModel):
    place_id: str = Field(..., description="Goong place_id to fetch details for")
    has_deprecated_administrative_unit: bool = Field(
        default=False,
        description="Include deprecated administrative information",
    )
    timeout: int = Field(default=20, description="Request timeout in seconds")


class GoongPlaceDetailTool(BaseTool):
    name: str = "Goong Place Detail"
    description: str = "Get detailed place information from Goong place detail endpoint"
    args_schema: Type[BaseModel] = GoongPlaceDetailInput

    def _run(
        self,
        place_id: str,
        has_deprecated_administrative_unit: bool = False,
        timeout: int = 20,
    ) -> str:
        """Fetch place details (coords, address, name) for a Goong place_id."""
        client = GoongApiClient()
        data = client.get_json(
            "/place/detail",
            {
                "place_id": place_id,
                "has_deprecated_administrative_unit": has_deprecated_administrative_unit,
            },
            timeout=timeout,
        )

        result = data.get("result", {})
        location = result.get("geometry", {}).get("location", {})
        lines = [
            f"Status: {data.get('status', 'UNKNOWN')}",
            f"Name: {result.get('name', '(no name)')}",
            f"Address: {result.get('formatted_address', '(no address)')}",
            f"Lat/Lng: {location.get('lat', 'N/A')}, {location.get('lng', 'N/A')}",
            f"Place ID: {result.get('place_id', place_id)}",
            "Raw JSON:",
            json.dumps(data, ensure_ascii=False, indent=2),
        ]
        return "\n".join(lines)


class GoongDistanceMatrixInput(BaseModel):
    origins: str = Field(..., description="One or many origin coordinates, separated by |")
    destinations: str = Field(..., description="One or many destination coordinates, separated by |")
    vehicle: str = Field(
        default="car",
        description="Vehicle mode. Must be one of: car, bike, truck, taxi, hd. Do NOT use 'motorcycle'.",
    )
    timeout: int = Field(default=20, description="Request timeout in seconds")


class GoongDistanceMatrixTool(BaseTool):
    name: str = "Goong Distance Matrix"
    description: str = "Get travel distance and duration matrix between origins and destinations"
    args_schema: Type[BaseModel] = GoongDistanceMatrixInput

    def _run(
        self,
        origins: str,
        destinations: str,
        vehicle: str = "car",
        timeout: int = 20,
    ) -> str:
        """Compute a travel-time/distance matrix between origins and destinations via Goong."""
        allowed = {"car", "bike", "truck", "taxi", "hd"}
        if vehicle not in allowed:
            return f"Error: invalid vehicle '{vehicle}'. Allowed values: {', '.join(sorted(allowed))}"

        client = GoongApiClient()
        data = client.get_json(
            "/distancematrix",
            {
                "origins": origins,
                "destinations": destinations,
                "vehicle": vehicle,
            },
            timeout=timeout,
        )

        rows = data.get("rows", [])
        lines = [
            "Distance Matrix Summary:",
            f"Rows: {len(rows)}",
        ]

        if rows:
            elements = rows[0].get("elements", [])
            for idx, element in enumerate(elements[:10], start=1):
                dist_text = element.get("distance", {}).get("text", "N/A")
                dur_text = element.get("duration", {}).get("text", "N/A")
                status = element.get("status", "UNKNOWN")
                lines.append(f"{idx}. status={status}, distance={dist_text}, duration={dur_text}")

        lines.append("Raw JSON:")
        lines.append(json.dumps(data, ensure_ascii=False, indent=2))
        return "\n".join(lines)


class GoongTripInput(BaseModel):
    waypoints: str = Field(
        ...,
        description="Waypoint coordinates separated by semicolon (lat,lng;lat,lng;...)",
    )
    origin: Optional[str] = Field(default=None, description="Trip origin lat,lng")
    destination: Optional[str] = Field(default=None, description="Trip destination lat,lng")
    vehicle: str = Field(default="car", description="Vehicle mode")
    roundtrip: bool = Field(default=True, description="Whether route is a roundtrip")
    timeout: int = Field(default=30, description="Request timeout in seconds")


class GoongTripOptimizationTool(BaseTool):
    name: str = "Goong Trip Optimization"
    description: str = "Optimize waypoint order for an efficient multi-stop trip using Goong trip API"
    args_schema: Type[BaseModel] = GoongTripInput

    def _run(
        self,
        waypoints: str,
        origin: Optional[str] = None,
        destination: Optional[str] = None,
        vehicle: str = "car",
        roundtrip: bool = True,
        timeout: int = 30,
    ) -> str:
        """Optimize the order of trip waypoints for an efficient route via Goong."""
        allowed = {"car", "bike", "motorcycle", "truck", "taxi", "hd"}
        if vehicle not in allowed:
            return f"Error: invalid vehicle '{vehicle}'. Allowed values: {', '.join(sorted(allowed))}"

        client = GoongApiClient()
        data = client.get_json(
            "/trip",
            {
                "origin": origin,
                "destination": destination,
                "waypoints": waypoints,
                "vehicle": vehicle,
                "roundtrip": roundtrip,
            },
            timeout=timeout,
        )

        trips = data.get("trips", [])
        waypoints_data = data.get("waypoints", [])

        lines = [
            f"Code: {data.get('code', 'UNKNOWN')}",
            f"Trips: {len(trips)}",
            f"Waypoints in response: {len(waypoints_data)}",
        ]

        if trips:
            first = trips[0]
            lines.append(f"Trip distance (meters): {first.get('distance', 'N/A')}")
            lines.append(f"Trip duration (seconds): {first.get('duration', 'N/A')}")
            lines.append(f"Legs: {len(first.get('legs', []))}")

        if waypoints_data:
            lines.append("Optimized waypoint order (first 10):")
            for idx, wp in enumerate(waypoints_data[:10], start=1):
                lines.append(
                    f"{idx}. waypoint_index={wp.get('waypoint_index', 'N/A')}, "
                    f"trips_index={wp.get('trips_index', 'N/A')}, "
                    f"location={wp.get('location', 'N/A')}"
                )

        lines.append("Raw JSON:")
        lines.append(json.dumps(data, ensure_ascii=False, indent=2))
        return "\n".join(lines)


__all__ = [
    "GoongAutocompleteTool",
    "GoongGeocodeTool",
    "GoongReverseGeocodeTool",
    "GoongPlaceDetailTool",
    "GoongDistanceMatrixTool",
    "GoongTripOptimizationTool",
]
