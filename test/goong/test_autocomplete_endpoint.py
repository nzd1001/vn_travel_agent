#!/usr/bin/env python
"""Test script for Goong Place Autocomplete API endpoint."""

import argparse
import json
import os
import sys
from urllib import error, parse, request

from dotenv import load_dotenv


def get_goong_api_key() -> str:
    """Read Goong API key from common environment variable names."""
    return (
         os.getenv("GOONG_KEY", "").strip()
    )


def build_url(
    input_text: str,
    api_key: str,
    location: str,
    limit: int,
    radius: float,
    more_compound: bool,
) -> str:
    """Build request URL for Goong autocomplete endpoint."""
    params = {
        "input": input_text,
        "api_key": api_key,
        "location": location,
        "limit": str(limit),
        "radius": str(radius),
        "more_compound": "true" if more_compound else "false",
    }
    return "https://rsapi.goong.io/place/autocomplete?" + parse.urlencode(params)


def call_goong_autocomplete(
    input_text: str,
    location: str,
    limit: int,
    radius: float,
    more_compound: bool,
    timeout: int,
) -> dict:
    """Call Goong autocomplete endpoint and return parsed JSON response."""
    api_key = get_goong_api_key()
    if not api_key:
        raise ValueError(
            "Missing Goong API key. Set GOONG_API_KEY (or GOONG_KEY/goong_api_key) in .env"
        )

    url = build_url(
        input_text=input_text,
        api_key=api_key,
        location=location,
        limit=limit,
        radius=radius,
        more_compound=more_compound,
    )

    req = request.Request(
        url,
        headers={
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
        raise RuntimeError(f"HTTP {http_err.code}: {body or str(http_err)}") from http_err
    except error.URLError as url_err:
        raise RuntimeError(f"Network error: {url_err.reason}") from url_err

    try:
        return json.loads(raw)
    except json.JSONDecodeError as decode_err:
        raise RuntimeError(f"Non-JSON response: {raw}") from decode_err


def main() -> int:
    parser = argparse.ArgumentParser(description="Test Goong Place Autocomplete API")
    parser.add_argument("--input", default="aqua", help="Search keyword (required by API)")
    parser.add_argument(
        "--location",
        default="10.700920276971795,106.73296613898738",
        help="Preferred location as 'lat,lng'",
    )
    parser.add_argument("--limit", type=int, default=10, help="Max number of results")
    parser.add_argument("--radius", type=float, default=10, help="Search radius in km")
    parser.add_argument(
        "--more-compound",
        action="store_true",
        help="Set more_compound=true",
    )
    parser.add_argument("--timeout", type=int, default=20, help="Request timeout in seconds")
    parser.add_argument("--raw", action="store_true", help="Print full JSON response")
    args = parser.parse_args()

    load_dotenv()

    try:
        data = call_goong_autocomplete(
            input_text=args.input,
            location=args.location,
            limit=args.limit,
            radius=args.radius,
            more_compound=args.more_compound,
            timeout=args.timeout,
        )
    except Exception as exc:
        print("Goong endpoint test FAILED")
        print(f"Reason: {exc}")
        return 1

    status = data.get("status", "UNKNOWN")
    predictions = data.get("predictions", [])

    print("Goong endpoint test PASSED")
    print(f"Status: {status}")
    print(f"Predictions count: {len(predictions)}")

    for idx, item in enumerate(predictions[:5], start=1):
        desc = item.get("description", "(no description)")
        place_id = item.get("place_id", "(no place_id)")
        print(f"{idx}. {desc}")
        print(f"   place_id: {place_id}")

    if args.raw:
        print("\nFull response JSON:\n")
        print(json.dumps(data, indent=2, ensure_ascii=False))

    return 0


if __name__ == "__main__":
    sys.exit(main())
