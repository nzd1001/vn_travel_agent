#!/usr/bin/env python
"""Simple endpoint test for OpenWeather Assistant API."""

import argparse
import json
import os
import sys
from urllib import error, request

from dotenv import load_dotenv


def get_api_key() -> str:
    """Get OpenWeather API key from supported environment variable names."""
    return (
        os.getenv("OPENWEATHER_KEY", "").strip()
    )


def call_openweather_assistant(prompt: str, timeout: int = 20) -> dict:
    """Call OpenWeather Assistant session endpoint and return parsed JSON."""
    api_key = get_api_key()
    if not api_key:
        raise ValueError(
            "Missing OpenWeather API key. Set OPENWEATHER_KEY (or OPENWEATHER_API_KEY/openweather_key) in .env"
        )

    body = json.dumps({"prompt": prompt}).encode("utf-8")
    req = request.Request(
        "https://api.openweathermap.org/assistant/session",
        data=body,
        headers={
            "Content-Type": "application/json",
            "X-Api-Key": api_key,
        },
        method="POST",
    )

    try:
        with request.urlopen(req, timeout=timeout) as resp:
            response_text = resp.read().decode("utf-8", errors="replace")
    except error.HTTPError as http_err:
        raw = http_err.read().decode("utf-8", errors="replace") if hasattr(http_err, "read") else ""
        raise RuntimeError(f"HTTP {http_err.code}: {raw or str(http_err)}") from http_err
    except error.URLError as url_err:
        raise RuntimeError(f"Network error: {url_err.reason}") from url_err

    try:
        return json.loads(response_text)
    except json.JSONDecodeError as decode_err:
        raise RuntimeError(f"Non-JSON response: {response_text}") from decode_err


def main() -> int:
    parser = argparse.ArgumentParser(description="Test OpenWeather Assistant session endpoint")
    parser.add_argument(
        "--prompt",
        default="What is the weather like in Da Nang this week and what should I pack?",
        help="Prompt to send to the OpenWeather assistant endpoint",
    )
    parser.add_argument(
        "--timeout",
        type=int,
        default=20,
        help="Request timeout in seconds",
    )
    parser.add_argument(
        "--raw",
        action="store_true",
        help="Print full JSON response",
    )
    args = parser.parse_args()

    load_dotenv()

    try:
        data = call_openweather_assistant(prompt=args.prompt, timeout=args.timeout)
    except Exception as exc:
        print("OpenWeather endpoint test FAILED")
        print(f"Reason: {exc}")
        return 1

    print("OpenWeather endpoint test PASSED")

    answer = data.get("answer")
    session_id = data.get("session_id")

    if answer:
        print("\nAssistant answer:\n")
        print(answer)

    if session_id:
        print(f"\nSession ID: {session_id}")

    if args.raw:
        print("\nFull response JSON:\n")
        print(json.dumps(data, indent=2, ensure_ascii=False))

    return 0


if __name__ == "__main__":
    sys.exit(main())
