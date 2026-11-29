
import os
import re
import certifi
import airportsdata
import pycountry
import requests
from dotenv import load_dotenv

# Load environment variables from the project .env file
load_dotenv()

# Configure SSL certificates
os.environ["SSL_CERT_FILE"] = certifi.where()
os.environ["REQUESTS_CA_BUNDLE"] = certifi.where()

API_KEY = os.getenv("AVIATIONSTACK_API_KEY")
DEFAULT_ORIGIN_IATA = os.getenv("DEFAULT_ORIGIN_IATA", "BLR").upper()

BASE_URL = "https://api.aviationstack.com/v1/flights"

AIRPORTS = airportsdata.load("IATA")


COUNTRY_ALIASES = {
    "usa": "US",
    "u.s.a": "US",
    "america": "US",
    "united states": "US",
    "uk": "GB",
    "britain": "GB",
    "england": "GB",
    "uae": "AE",
    "dubai": "AE",
    "south korea": "KR",
    "korea": "KR",
    "russia": "RU",
    "vietnam": "VN",
    "bangladesh": "BD",
    "india": "IN",
    "japan": "JP",
    "china": "CN",
    "singapore": "SG",
    "malaysia": "MY",
    "thailand": "TH",
    "indonesia": "ID",
    "nepal": "NP",
    "qatar": "QA",
    "saudi arabia": "SA",
    "turkey": "TR",
    "canada": "CA",
    "australia": "AU",
    "germany": "DE",
    "france": "FR",
    "italy": "IT",
    "spain": "ES",
}


COUNTRY_MAIN_AIRPORT = {
    "US": "JFK",
    "GB": "LHR",
    "AE": "DXB",
    "KR": "ICN",
    "RU": "SVO",
    "VN": "SGN",
    "BD": "DAC",
    "IN": "DEL",
    "JP": "NRT",
    "CN": "PEK",
    "SG": "SIN",
    "MY": "KUL",
    "TH": "BKK",
    "ID": "CGK",
    "NP": "KTM",
    "QA": "DOH",
    "SA": "RUH",
    "TR": "IST",
    "CA": "YYZ",
    "AU": "SYD",
    "DE": "FRA",
    "FR": "CDG",
    "IT": "FCO",
    "ES": "MAD",
}


CITY_MAIN_AIRPORT = {
    "dhaka": "DAC",
    "delhi": "DEL",
    "new delhi": "DEL",
    "mumbai": "BOM",
    "kolkata": "CCU",
    "chennai": "MAA",
    "bangalore": "BLR",
    "bengaluru": "BLR",
    "tokyo": "NRT",
    "osaka": "KIX",
    "kyoto": "KIX",
    "new york": "JFK",
    "london": "LHR",
    "dubai": "DXB",
    "singapore": "SIN",
    "kuala lumpur": "KUL",
    "bangkok": "BKK",
    "doha": "DOH",
    "istanbul": "IST",
    "toronto": "YYZ",
    "sydney": "SYD",
    "paris": "CDG",
    "rome": "FCO",
    "madrid": "MAD",
    "frankfurt": "FRA",
}


def clean_text(text: str) -> str:
    text = text.lower().strip()
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    text = re.sub(r"\s+", " ", text)

    stop_words = {
        "flight", "flights", "ticket", "tickets",
        "trip", "travel", "plan", "complete",
        "days", "day", "including", "hotel",
        "hotels", "sightseeing", "under",
        "budget", "info", "information"
    }

    words = [word for word in text.split() if word not in stop_words]
    return " ".join(words).strip()


def country_name_to_code(text: str):
    text = clean_text(text)

    if text in COUNTRY_ALIASES:
        return COUNTRY_ALIASES[text]

    try:
        country = pycountry.countries.lookup(text)
        return country.alpha_2
    except LookupError:
        pass

    for alias, code in COUNTRY_ALIASES.items():
        if re.search(rf"\b{re.escape(alias)}\b", text):
            return code

    return None


def get_best_airport_for_country(country_code: str):
    preferred = COUNTRY_MAIN_AIRPORT.get(country_code)

    if preferred and preferred in AIRPORTS:
        return preferred

    candidates = []

    for iata, airport in AIRPORTS.items():
        country = str(airport.get("country", "")).upper()

        if country != country_code:
            continue

        name = str(airport.get("name", "")).lower()
        score = 0

        if "international" in name:
            score += 50

        if "capital" in name:
            score += 20

        candidates.append((score, iata))

    if not candidates:
        return None

    candidates.sort(reverse=True)
    return candidates[0][1]


def resolve_location_to_iata(location: str):
    if not location:
        return None

    raw = location.strip()

    # Direct IATA code
    if re.fullmatch(r"[A-Za-z]{3}", raw):
        code = raw.upper()
        if code in AIRPORTS:
            return code

    location_clean = clean_text(raw)

    if not location_clean:
        return None

    # Preferred city airport
    if location_clean in CITY_MAIN_AIRPORT:
        return CITY_MAIN_AIRPORT[location_clean]

    # Preferred country airport
    country_code = country_name_to_code(location_clean)

    if country_code:
        airport = get_best_airport_for_country(country_code)
        if airport:
            return airport

    # Search airport database for city matches
    matches = []

    for iata, airport in AIRPORTS.items():
        city = str(airport.get("city", "")).lower().strip()
        name = str(airport.get("name", "")).lower().strip()

        score = 0

        if city == location_clean:
            score += 100
        elif location_clean in city:
            score += 70

        if location_clean in name:
            score += 50

        if "international" in name:
            score += 10

        if score:
            matches.append((score, iata))

    if matches:
        matches.sort(reverse=True)
        return matches[0][1]

    return None


def parse_route(query: str):
    q = query.strip()
    q_lower = q.lower()

    # Global flight search
    global_keywords = [
        "all country",
        "all countries",
        "global flight",
        "global flights",
        "all flight",
        "all flights",
        "worldwide flight",
        "worldwide flights",
    ]

    if any(keyword in q_lower for keyword in global_keywords):
        return None, None

    # Explicit IATA route, e.g. BLR to KTM
    codes = re.findall(r"\b[A-Z]{3}\b", q)

    if len(codes) >= 2:
        if codes[0] in AIRPORTS and codes[1] in AIRPORTS:
            return codes[0], codes[1]

    # Pattern: from X to Y
    match = re.search(
        r"\bfrom\s+(.+?)\s+to\s+(.+?)(?:\s+(?:on|for|under|including|with|in|at)\b|[.!?]|$)",
        q_lower
    )

    if match:
        origin = resolve_location_to_iata(match.group(1))
        destination = resolve_location_to_iata(match.group(2))
        return origin, destination

    # Pattern: to Y from X
    match = re.search(
        r"\bto\s+(.+?)\s+from\s+(.+?)(?:\s+(?:on|for|under|including|with|in|at)\b|[.!?]|$)",
        q_lower
    )

    if match:
        destination = resolve_location_to_iata(match.group(1))
        origin = resolve_location_to_iata(match.group(2))
        return origin, destination

    # Pattern: X trip from Y
    # Example: Japan trip from Bangladesh
    match = re.search(r"\bfrom\s+(.+?)\s*$", q_lower)

    if match:
        origin_text = match.group(1)
        origin = resolve_location_to_iata(origin_text)

        destination_text = q_lower[:match.start()].strip()
        destination = resolve_location_to_iata(destination_text)

        if origin and destination:
            return origin, destination

        if origin:
            return origin, None

    # Pattern: trip to Y
    match = re.search(r"\bto\s+(.+?)\s*$", q_lower)

    if match:
        destination = resolve_location_to_iata(match.group(1))
        return DEFAULT_ORIGIN_IATA, destination

    # Fallback: one destination mentioned
    for location in sorted(
        list(CITY_MAIN_AIRPORT) + list(COUNTRY_ALIASES),
        key=len,
        reverse=True
    ):
        if re.search(rf"\b{re.escape(location)}\b", q_lower):
            destination = resolve_location_to_iata(location)

            if destination and destination != DEFAULT_ORIGIN_IATA:
                return DEFAULT_ORIGIN_IATA, destination

    return None, None


def format_flight(flight: dict):
    airline = (flight.get("airline") or {}).get("name") or "Unknown airline"
    flight_number = (flight.get("flight") or {}).get("iata") or "Unknown flight number"
    status = flight.get("flight_status") or "Unknown"

    dep = flight.get("departure") or {}
    arr = flight.get("arrival") or {}

    dep_delay = dep.get("delay")
    arr_delay = arr.get("delay")

    dep_delay_text = f"{dep_delay} minutes" if dep_delay is not None else "N/A"
    arr_delay_text = f"{arr_delay} minutes" if arr_delay is not None else "N/A"

    return f"""
Airline: {airline}
Flight: {flight_number}
Status: {status}

Departure:
- Airport: {dep.get("airport") or "Unknown"}
- IATA: {dep.get("iata") or "Unknown"}
- Terminal: {dep.get("terminal") or "N/A"}
- Gate: {dep.get("gate") or "N/A"}
- Scheduled: {dep.get("scheduled") or "Unknown"}
- Delay: {dep_delay_text}

Arrival:
- Airport: {arr.get("airport") or "Unknown"}
- IATA: {arr.get("iata") or "Unknown"}
- Terminal: {arr.get("terminal") or "N/A"}
- Gate: {arr.get("gate") or "N/A"}
- Scheduled: {arr.get("scheduled") or "Unknown"}
- Delay: {arr_delay_text}
""".strip()


def search_flights(query: str, limit: int = 10):
    if not API_KEY:
        return "ERROR: AVIATIONSTACK_API_KEY is missing from your .env file."

    dep_iata, arr_iata = parse_route(query)

    params = {
        "access_key": API_KEY,
        "limit": min(max(limit, 1), 100),
    }

    if dep_iata:
        params["dep_iata"] = dep_iata

    if arr_iata:
        params["arr_iata"] = arr_iata

    try:
        response = requests.get(
            BASE_URL,
            params=params,
            timeout=30
        )

        response.raise_for_status()
        data = response.json()

    except requests.exceptions.Timeout:
        return "ERROR: AviationStack request timed out."

    except requests.exceptions.HTTPError as error:
        return f"ERROR: HTTP request failed: {error}\n{response.text[:500]}"

    except requests.exceptions.RequestException as error:
        return f"ERROR: Flight API request failed: {error}"

    except ValueError:
        return "ERROR: AviationStack returned invalid JSON."

    if "error" in data:
        error = data["error"]

        return (
            "FLIGHT API ERROR\n"
            f"Code: {error.get('code', 'Unknown')}\n"
            f"Message: {error.get('message', 'Unknown error')}"
        )

    flight_data = data.get("data", [])

    if not flight_data:
        return (
            f"No flight records found for {dep_iata or 'any departure'} "
            f"to {arr_iata or 'any arrival'}.\n"
            "This can happen when the API has no matching records "
            "or your plan does not provide the requested coverage."
        )

    if dep_iata and arr_iata:
        route_info = f"Flights from {dep_iata} to {arr_iata}"
    elif dep_iata:
        route_info = f"Flights departing from {dep_iata}"
    elif arr_iata:
        route_info = f"Flights arriving at {arr_iata}"
    else:
        route_info = "Global flight records"

    formatted_flights = [
        format_flight(flight)
        for flight in flight_data[:limit]
    ]

    return (
        f"{route_info}\n"
        f"Records returned: {len(formatted_flights)}\n\n"
        + "\n\n------------------------------\n\n".join(formatted_flights)
    )


if __name__ == "__main__":
    test_queries = [
        "Plan a 7 days Japan trip from Bangladesh",
        "Plan a 7 days trip from Bangalore to Nepal",
        "all country flight info",
    ]

    for query in test_queries:
        print("\n" + "=" * 80)
        print("SEARCH:", query)
        print("=" * 80)
        print(search_flights(query, limit=5))
