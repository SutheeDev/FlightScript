import os
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta

import requests
from dotenv import load_dotenv

load_dotenv()

SERPAPI_URL = "https://serpapi.com/search"
ORIGIN = "JFK,EWR,LGA"
# To add/remove a destination, edit this dict. The key is the IATA airport
# code sent to SerpApi; the value is the readable label shown in the email.
DESTINATIONS = {
    "BKK": "Bangkok, Thailand",
    "HND": "Tokyo, Japan",
    "VCE": "Venice, Italy",
    "TPE": "Taipei, Taiwan",
    "ICN": "Seoul, South Korea",
    "SGN": "Ho Chi Minh City, Vietnam",
    "DPS": "Bali, Indonesia",
    "FUK": "Fukuoka, Japan",
}
TRIP_LENGTH_DAYS = 7


def _call_serpapi(outbound: date, destination: str) -> dict:
    api_key = os.environ.get("SERPAPI_KEY")
    if not api_key:
        raise RuntimeError("SERPAPI_KEY environment variable not set")
    return_date = outbound + timedelta(days=TRIP_LENGTH_DAYS)
    params = {
        "engine": "google_flights",
        "departure_id": ORIGIN,
        "arrival_id": destination,
        "outbound_date": outbound.isoformat(),
        "return_date": return_date.isoformat(),
        "type": "1",
        "currency": "USD",
        "hl": "en",
        "api_key": api_key,
    }
    last_exc: Exception | None = None
    for attempt in range(2):
        try:
            resp = requests.get(SERPAPI_URL, params=params, timeout=30)
            resp.raise_for_status()
            return resp.json()
        except requests.exceptions.HTTPError as e:
            if e.response is not None and e.response.status_code < 500:
                raise
            last_exc = e
        except requests.exceptions.RequestException as e:
            last_exc = e
        if attempt == 0:
            time.sleep(3)
    raise last_exc


def _cheapest_from_response(data: dict) -> dict | None:
    """Return the single cheapest flight option from a SerpApi response."""
    flights = (data.get("best_flights") or []) + (data.get("other_flights") or [])
    priced = [f for f in flights if f.get("price") is not None]
    if not priced:
        return None
    return min(priced, key=lambda f: f["price"])


def _airlines_from_flight(flight: dict) -> list[str]:
    """Unique airline names across a flight's legs, in order."""
    seen = []
    for leg in flight.get("flights") or []:
        name = leg.get("airline")
        if name and name not in seen:
            seen.append(name)
    return seen


def search_one(outbound: date, destination: str) -> dict | None:
    """Search one destination for one outbound date. Returns a summary dict or None."""
    data = _call_serpapi(outbound, destination)
    cheapest = _cheapest_from_response(data)
    if not cheapest:
        return None
    return {
        "destination": destination,
        "destination_label": DESTINATIONS.get(destination, destination),
        "outbound_date": outbound.isoformat(),
        "return_date": (outbound + timedelta(days=TRIP_LENGTH_DAYS)).isoformat(),
        "price": cheapest.get("price"),
        "airlines": _airlines_from_flight(cheapest),
        "stops": len(cheapest.get("layovers") or []),
        "duration_minutes": cheapest.get("total_duration"),
        "search_url": (data.get("search_metadata") or {}).get("google_flights_url"),
        "price_insights": data.get("price_insights"),
        "flight": cheapest,
    }


def search_cheapest(outbound: date) -> tuple[list[dict], list[dict]]:
    """
    Search all destinations for one outbound date.
    Returns (results, errors). Results are sorted cheapest first.
    Errors is a list of {"destination": code, "error": str}.
    """
    results: list[dict] = []
    errors: list[dict] = []

    def _fetch(dest: str) -> tuple[str, dict | None, str | None]:
        try:
            return dest, search_one(outbound, dest), None
        except Exception as e:
            return dest, None, f"{type(e).__name__}: {e}"

    with ThreadPoolExecutor(max_workers=len(DESTINATIONS)) as executor:
        futures = {executor.submit(_fetch, dest): dest for dest in DESTINATIONS}
        for future in as_completed(futures):
            dest, result, err = future.result()
            if err:
                print(f"  [error] {dest}: {err}")
                errors.append({"destination": dest, "error": err})
            elif result:
                results.append(result)

    results.sort(key=lambda r: r["price"])
    return results, errors


if __name__ == "__main__":
    # Manual smoke test. WARNING: this burns 8 SerpApi calls (one per destination).
    test_outbound = date.today() + timedelta(days=305)
    print(f"Searching outbound {test_outbound.isoformat()}...")
    results, errors = search_cheapest(test_outbound)
    if not results:
        print("No results.")
    else:
        print(f"\nResults (cheapest first):")
        for r in results:
            print(f"  {r['destination']}: ${r['price']} (return {r['return_date']})")
    if errors:
        print(f"\nErrors ({len(errors)}):")
        for e in errors:
            print(f"  {e['destination']}: {e['error']}")
