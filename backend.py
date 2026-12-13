import os
import re
import json
import math
import uuid
import operator
from datetime import date, datetime, timedelta
from typing import TypedDict, Annotated
from psycopg_pool import ConnectionPool

import certifi
import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

from langgraph.graph import StateGraph, START, END
from langgraph.checkpoint.postgres import PostgresSaver

from langchain_core.messages import (
    AnyMessage,
    HumanMessage,
    AIMessage,
    SystemMessage,
)
from langchain_groq import ChatGroq

from tools.tavily_tool import tavily_search
from tools.flight_tool import search_flights


# =====================================================================
# DESIGN IDEA
# ---------------------------------------------------------------------
# The LLM is used only for things it is good at (reading the request,
# writing descriptions). Everything that must be exactly right is done
# in plain Python:
#   - dates, weekdays, number of days / nights
#   - night allocation per city
#   - day headers of the itinerary (the LLM cannot change them)
#   - hotel names (kept only if they really appear in the search results)
#   - budget arithmetic
# =====================================================================


# =========================
# Environment Configuration
# =========================

load_dotenv()

os.environ["SSL_CERT_FILE"] = certifi.where()
os.environ["REQUESTS_CA_BUNDLE"] = certifi.where()


def get_database_url():
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise ValueError("DATABASE_URL is missing. Please add it to your .env file.")
    return database_url


GROQ_API_KEY = os.getenv("GROQ_API_KEY")
if not GROQ_API_KEY:
    raise ValueError("GROQ_API_KEY is missing. Please add it to your .env file.")


# =========================
# LLM Configuration
# =========================

# For reading the request / extracting data: deterministic.
json_llm = ChatGroq(
    model="openai/gpt-oss-120b",
    api_key=GROQ_API_KEY,
    temperature=0,
    max_tokens=2500,
)

# For writing itinerary text and tips.
llm = ChatGroq(
    model="openai/gpt-oss-120b",
    api_key=GROQ_API_KEY,
    temperature=0.2,
    max_tokens=4000,
)

DAYS_PER_CHUNK = 7  # itinerary is written in chunks, so any trip length works
MAX_TRIP_DAYS = 60


# =========================
# Small helpers
# =========================

WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday",
            "Friday", "Saturday", "Sunday"]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def fmt_date(d):
    return f"{d.day} {MONTHS[d.month - 1]} {d.year}" if d else None


def parse_iso(value):
    if not value:
        return None
    try:
        return datetime.strptime(str(value)[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def to_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def to_number(value):
    try:
        n = float(value)
        return n if n >= 0 and math.isfinite(n) else None
    except (TypeError, ValueError):
        return None


def inr(value):
    return f"₹{value:,.0f}"


def norm(text):
    return re.sub(r"\s+", " ", str(text).lower()).strip()


def ask(model, system, prompt):
    response = model.invoke([
        SystemMessage(content=system),
        HumanMessage(content=prompt),
    ])
    return response.content or ""


def extract_json(text):
    if not text:
        return None
    text = re.sub(r"```(?:json)?", "", text).strip()
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        return json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return None


def ask_json(system, prompt):
    """Ask for JSON; retry once if the reply cannot be parsed."""
    calls = 0
    for _ in range(2):
        calls += 1
        data = extract_json(ask(json_llm, system, prompt))
        if isinstance(data, dict):
            return data, calls
    return None, calls


# =========================
# Trip building (pure Python)
# =========================

def allocate_nights(route, nights, requested):
    """Use the user's own split if it is valid, otherwise split evenly."""
    if isinstance(requested, dict):
        lookup = {norm(k): to_int(v) for k, v in requested.items()}
        values = [lookup.get(norm(c)) for c in route]
        if all(v is not None and v >= 0 for v in values) and sum(values) == nights:
            return values

    base, extra = divmod(nights, len(route))
    return [base + (1 if i < extra else 0) for i in range(len(route))]


def build_days(route, alloc, days, start):
    """Create the exact day-by-day skeleton: date, weekday, where to sleep."""
    overnights = []
    for city, count in zip(route, alloc):
        overnights += [city] * count

    skeleton = []
    previous = route[0]

    for i in range(days):
        d = start + timedelta(days=i) if start else None
        stay = overnights[i] if i < len(overnights) else None

        skeleton.append({
            "day": i + 1,
            "date": fmt_date(d),
            "weekday": WEEKDAYS[d.weekday()] if d else None,
            "from": previous,
            "stay": stay,
            "is_arrival": i == 0,
            "is_departure": i == days - 1,
        })

        previous = stay or previous

    return skeleton


def day_line(d):
    parts = [f"Day {d['day']}"]
    if d["date"]:
        parts.append(f"{d['date']} ({d['weekday']})")
    parts.append(f"starts in {d['from']}")
    parts.append(
        f"sleeps in {d['stay']}" if d["stay"] else "no overnight stay"
    )
    if d["is_arrival"]:
        parts.append("ARRIVAL DAY")
    if d["is_departure"]:
        parts.append("DEPARTURE DAY")
    return " | ".join(parts)


def day_header(d):
    text = f"Day {d['day']}"
    if d["date"]:
        text += f" – {d['date']} ({d['weekday']})"
    if d["stay"]:
        text += f" – Overnight: {d['stay']}"
    elif d["is_departure"]:
        text += " – Departure"
    return text


def build_trip(raw, today):
    """Turn the LLM's raw extraction into a validated trip plan."""
    trip = {"conflicts": [], "assumptions": [], "clarification": None}

    # ---- route ----
    route = []
    for city in raw.get("route") or []:
        city = str(city).strip()
        if city and (not route or norm(route[-1]) != norm(city)):
            route.append(city)
    if not route and raw.get("destination_country"):
        route = [str(raw["destination_country"]).strip()]

    # ---- dates and duration ----
    start = parse_iso(raw.get("start_date"))
    end = parse_iso(raw.get("end_date"))
    days = to_int(raw.get("days"))
    nights = to_int(raw.get("nights"))

    if days is None and nights is not None:
        days = nights + 1

    if start and end:
        span = (end - start).days + 1
        if span < 1:
            trip["conflicts"].append(
                "The end date is before the start date, so the end date was ignored."
            )
            end = None
        else:
            if days is not None and days != span:
                trip["conflicts"].append(
                    f"You asked for {days} days but the dates "
                    f"{fmt_date(start)} to {fmt_date(end)} cover {span} days. "
                    f"The dates were followed."
                )
            days = span
    elif start and days:
        end = start + timedelta(days=days - 1)
    elif end and days:
        start = end - timedelta(days=days - 1)

    # ---- things we cannot continue without ----
    missing = []
    if not route:
        missing.append("which city or country you want to visit")
    if days is None:
        missing.append("how many days the trip should be (or the start and end dates)")
    elif days < 1 or days > MAX_TRIP_DAYS:
        missing.append(f"a trip length between 1 and {MAX_TRIP_DAYS} days")

    if missing:
        trip["clarification"] = (
            "I need a little more information to plan this trip: "
            + "; ".join(missing) + "."
        )
        return trip

    nights = days - 1

    # ---- travellers ----
    adults = to_int(raw.get("adults"))
    children = to_int(raw.get("children")) or 0
    if not adults or adults < 1:
        adults = 1
        trip["assumptions"].append("Number of adults was not given, so 1 adult is assumed.")
    travelers = adults + max(children, 0)

    origin = (str(raw["origin"]).strip() if raw.get("origin") else None)
    if not origin:
        trip["assumptions"].append(
            "Departure city was not given, so flights could not be searched."
        )

    if not start:
        trip["assumptions"].append(
            "No travel dates were given, so weekdays and dates are not shown "
            "and flight availability is not checked."
        )

    alloc = allocate_nights(route, nights, raw.get("nights_per_city"))
    if len(route) > 1 and raw.get("nights_split_stated_by_user") is not True:
        trip["assumptions"].append(
            "You did not specify nights per city, so a suggested split was used: "
            + ", ".join(f"{c} {n}" for c, n in zip(route, alloc)) + "."
        )
    skeleton = build_days(route, alloc, days, start)

    trip.update({
        "origin": origin,
        "country": (str(raw["destination_country"]).strip()
                    if raw.get("destination_country") else None),
        "route": route,
        "alloc": alloc,
        "days": days,
        "nights": nights,
        "start": start.isoformat() if start else None,
        "end": end.isoformat() if end else None,
        "adults": adults,
        "children": children,
        "travelers": travelers,
        "budget": raw.get("budget"),
        "preferences": raw.get("preferences"),
        "skeleton": skeleton,
        "day_trip_cities": [c for c, n in zip(route, alloc) if n == 0],
    })
    return trip


# =========================
# State
# =========================

class TravelState(TypedDict):
    messages: Annotated[list[AnyMessage], operator.add]
    user_query: str
    trip: dict
    flight_results: str
    hotel_results: str
    hotels: dict
    itinerary: str
    budget: dict
    final_answer: str
    warnings: list
    llm_calls: int


# =========================
# Plan Agent (reads the request)
# =========================

PLAN_SCHEMA = """{
  "origin": "departure city, or null",
  "destination_country": "country, or null",
  "route": ["cities in the order they are visited"],
  "nights_per_city": {"CityName": number_of_nights},
  "nights_split_stated_by_user": true or false,
  "start_date": "YYYY-MM-DD or null",
  "end_date": "YYYY-MM-DD or null",
  "days": number or null,
  "nights": number or null,
  "adults": number or null,
  "children": number or null,
  "budget": "budget exactly as the user wrote it, or null",
  "preferences": "interests, hotel level, food needs, pace, etc., or null"
}"""


def plan_agent(state: TravelState):
    today = date.today()

    prompt = (
        f"Today's date is {today.isoformat()}.\n"
        "Read the travel request and reply with ONLY one JSON object in this shape:\n"
        f"{PLAN_SCHEMA}\n\n"
        "Rules:\n"
        "- Use null for anything the user did not state. Never guess.\n"
        "- Resolve relative dates ('next Friday') using today's date.\n"
        "- If a date has no year, use the next future occurrence.\n"
        "- 'route' must contain only places the user asked for, in order.\n"
        "- 'nights_per_city': if the user gave a split, copy it and set "
        "nights_split_stated_by_user to true. If not, suggest a sensible split "
        "(more nights for the bigger or more important cities) that adds up to "
        "the total nights, and set nights_split_stated_by_user to false.\n\n"
        f"USER REQUEST:\n{state['user_query']}"
    )

    raw, calls = ask_json(
        "You extract structured data from travel requests. Output JSON only.",
        prompt,
    )

    warnings = []

    if raw is None:
        trip = {
            "clarification": "I could not understand the request. Please tell me "
                             "where you want to go, for how many days and from which city."
        }
    else:
        trip = build_trip(raw, today)

        start = parse_iso(trip.get("start"))
        if start and start < today:
            warnings.append(
                f"The start date {fmt_date(start)} is in the past, "
                "so live flight data cannot be relied on."
            )
        elif start and start == today:
            warnings.append(
                "The trip starts today, so flights earlier today may already have left."
            )
        warnings += trip.get("conflicts", [])

    result = {
        "trip": trip,
        "warnings": warnings,
        "llm_calls": state.get("llm_calls", 0) + calls,
    }

    if trip.get("clarification"):
        result["final_answer"] = trip["clarification"]
        result["messages"] = [AIMessage(content=trip["clarification"])]

    return result


def after_plan(state: TravelState):
    return "stop" if state["trip"].get("clarification") else "go"


# =========================
# Flight Agent
# =========================

def flight_agent(state: TravelState):
    trip = state["trip"]
    warnings = list(state.get("warnings", []))

    if not trip.get("origin"):
        return {
            "flight_results": "No departure city was given, so flights were not searched.",
            "warnings": warnings,
        }

    start = parse_iso(trip.get("start"))
    end = parse_iso(trip.get("end"))
    first, last = trip["route"][0], trip["route"][-1]

    legs = [
        ("Outbound", trip["origin"], first, start),
        ("Return", last, trip["origin"], end),
    ]

    sections = []
    for label, a, b, d in legs:
        query = f"Flights from {a} to {b}"
        if d:
            query += f" on {d.isoformat()}"

        try:
            data = search_flights(query)
            text = str(data).strip() if data else ""
        except Exception as e:
            print(f"Flight Agent Error ({label}): {e}")
            text = ""

        if not text:
            text = "No records returned by the flight API."

        if re.search(r"\b(delay|gate|terminal|status)\b", text, re.IGNORECASE):
            warnings.append(
                f"{label} flight data looks like live flight-status data "
                "(delays/gates), not a bookable fare or future schedule."
            )

        sections.append(f"=== {label}: {a} → {b}" + (f" on {d.isoformat()}" if d else "") + f" ===\n{text}")

    return {
        "flight_results": "\n\n".join(sections),
        "warnings": warnings,
        "messages": [AIMessage(content="Flight search completed.")],
    }


# =========================
# Hotel Agent (one search per city, names verified)
# =========================

def verify_hotels(extracted, raw_by_city):
    """Keep a hotel only if its name really appears in that city's results."""
    extracted_by_city = {norm(k): v for k, v in (extracted or {}).items()}
    verified = {}

    for city, text in raw_by_city.items():
        haystack = norm(text)
        seen, items = set(), []

        for h in (extracted_by_city.get(norm(city)) or [])[:8]:
            if not isinstance(h, dict):
                continue
            name = str(h.get("name") or "").strip()
            if len(name) < 3 or norm(name) not in haystack or norm(name) in seen:
                continue
            seen.add(norm(name))

            price = str(h.get("price") or "").strip()
            if price and norm(price) not in haystack:
                price = ""

            url = str(h.get("url") or "").strip()
            if url and url.lower() not in text.lower():
                url = ""

            items.append({"name": name, "price": price, "url": url})

        verified[city] = items[:4]

    return verified


def hotel_agent(state: TravelState):
    trip = state["trip"]
    calls = 0

    raw_by_city = {}
    for city in trip["route"]:
        query = f"Best hotels in {city}"
        if trip.get("country") and norm(trip["country"]) != norm(city):
            query += f", {trip['country']}"
        query += f" for {trip['adults']} adults, price per night"
        if trip.get("preferences"):
            query += f", {trip['preferences']}"

        try:
            res = tavily_search(query)
            raw_by_city[city] = str(res).strip() if res else ""
        except Exception as e:
            print(f"Hotel Agent Error ({city}): {e}")
            raw_by_city[city] = ""

    hotel_results = "\n\n".join(
        f"=== {city} ===\n{text or 'No results returned.'}"
        for city, text in raw_by_city.items()
    )

    verified = {city: [] for city in raw_by_city}

    if any(raw_by_city.values()):
        blocks = "\n\n".join(
            f"=== {city} ===\n{text[:2000]}"
            for city, text in raw_by_city.items() if text
        )
        prompt = (
            "From the search results below, list real hotels / accommodation "
            "names for each city.\n"
            'Reply with ONLY JSON: {"CityName": [{"name": "", "price": "", "url": ""}]}\n'
            "Rules: copy names, prices and URLs exactly as written in the results; "
            "leave price/url empty if not written there; never add a hotel from "
            "your own knowledge; use the same city names as the headings.\n\n"
            + blocks
        )
        extracted, used = ask_json(
            "You extract hotel names from search results. Output JSON only.", prompt
        )
        calls += used
        verified = verify_hotels(extracted, raw_by_city)

    return {
        "hotel_results": hotel_results,
        "hotels": verified,
        "llm_calls": state.get("llm_calls", 0) + calls,
        "messages": [AIMessage(content="Hotel research completed.")],
    }


# =========================
# Itinerary Agent (chunked; headers made by Python)
# =========================

def parse_day_blocks(text):
    parts = re.split(r"\[\[\s*DAY\s*(\d+)\s*\]\]", text or "", flags=re.IGNORECASE)
    blocks = {}
    for i in range(1, len(parts) - 1, 2):
        number, body = int(parts[i]), parts[i + 1].strip()
        if body and number not in blocks:
            blocks[number] = body
    return blocks


def hotels_for_prompt(trip, hotels):
    lines = []
    for city, nights in zip(trip["route"], trip["alloc"]):
        names = [h["name"] for h in hotels.get(city, [])]
        lines.append(
            f"- {city} ({nights} nights): "
            + (", ".join(names) if names else "NO hotel name available in search results")
        )
    return "\n".join(lines)


def itinerary_agent(state: TravelState):
    trip = state["trip"]
    hotels = state.get("hotels", {})
    skeleton = trip["skeleton"]
    calls = 0

    all_days = "\n".join(day_line(d) for d in skeleton)
    hotel_text = hotels_for_prompt(trip, hotels)
    flight_text = str(state.get("flight_results", ""))[:1500]
    day_trips = trip.get("day_trip_cities") or []

    bodies = {}

    for chunk_start in range(0, len(skeleton), DAYS_PER_CHUNK):
        chunk = skeleton[chunk_start:chunk_start + DAYS_PER_CHUNK]
        needed = [d["day"] for d in chunk]

        for _attempt in range(2):
            if not needed:
                break

            prompt = f"""
Write the day-by-day plan for ONLY these days: {needed}.

TRIP: {trip['days']} days / {trip['nights']} nights, {trip['travelers']} traveler(s)
ROUTE: {' → '.join(trip['route'])}
PREFERENCES: {trip.get('preferences') or 'none stated'}
BUDGET STATED BY USER: {trip.get('budget') or 'none stated'}

FULL DAY SKELETON (fixed, do not change):
{all_days}

CITIES WITH NO OVERNIGHT STAY (visit only as a day trip if sensible): {day_trips or 'none'}

HOTELS FOUND IN SEARCH RESULTS (the only hotel names you may mention):
{hotel_text}

FLIGHT SEARCH RESULTS (may be incomplete):
{flight_text}

FORMAT - write each day as:
[[DAY 3]]
- Morning: ...
- Afternoon: ...
- Evening: ...
- Transport: ...
- Stay: ...

RULES:
- Output only the [[DAY n]] blocks for the days listed above. No other days.
- Do not write dates, weekdays or day titles; they are added automatically.
- Use the starting city, overnight city and arrival/departure flags from the skeleton.
- Moving between cities: name the realistic transport and approximate duration.
- Arrival day: the real arrival time is unknown, so keep it light and say
  the plan depends on the flight arrival time and immigration.
- Departure day: the departure time is unknown, so keep it short and tell the
  traveller to leave a safe buffer for the airport.
- No more than 3-4 activities per day, grouped by area, with rest time.
- 'Stay:' may name a hotel only from the list above. Otherwise write
  'Stay: choose accommodation in <city> (no hotel found in search results)'.
- Do not invent prices, opening hours, flight numbers or booking links.
- Use the weekday to avoid known weekly closures only when you are sure;
  otherwise suggest checking opening days.
""".strip()

            text = ask(
                llm,
                "You are a careful travel planner. Accuracy matters more than "
                "impressive writing. Never fabricate travel facts.",
                prompt,
            )
            calls += 1

            for number, body in parse_day_blocks(text).items():
                if number in needed:           # ignores any extra "Day 8"
                    bodies[number] = body

            needed = [n for n in needed if n not in bodies]

    parts = []
    for d in skeleton:
        body = bodies.get(
            d["day"],
            "_Details for this day could not be generated. Please plan it manually "
            "or run the request again._",
        )
        parts.append(f"### {day_header(d)}\n\n{body}")

    return {
        "itinerary": "\n\n".join(parts),
        "llm_calls": state.get("llm_calls", 0) + calls,
        "messages": [AIMessage(content="Itinerary completed.")],
    }


# =========================
# Budget Agent (LLM estimates, Python does all arithmetic)
# =========================

BUDGET_SCHEMA = """{
  "international_flight_per_traveler_inr": number or null,
  "intercity_transport_per_traveler_inr": number or null,
  "local_transport_per_traveler_per_day_inr": number or null,
  "hotel_double_room_per_night_inr": number or null,
  "breakfast_per_traveler_per_day_inr": number or null,
  "lunch_per_traveler_per_day_inr": number or null,
  "dinner_per_traveler_per_day_inr": number or null,
  "sightseeing_per_traveler_per_day_inr": number or null,
  "misc_per_traveler_per_day_inr": number or null,
  "notes": "one short sentence describing the price level and exchange rate assumed"
}"""

BUDGET_FIELDS = [
    "international_flight_per_traveler_inr",
    "intercity_transport_per_traveler_inr",
    "local_transport_per_traveler_per_day_inr",
    "hotel_double_room_per_night_inr",
    "breakfast_per_traveler_per_day_inr",
    "lunch_per_traveler_per_day_inr",
    "dinner_per_traveler_per_day_inr",
    "sightseeing_per_traveler_per_day_inr",
    "misc_per_traveler_per_day_inr",
]


def budget_agent(state: TravelState):
    trip = state["trip"]

    hotel_prices = []
    for city, items in state.get("hotels", {}).items():
        for h in items:
            if h.get("price"):
                hotel_prices.append(f"{city} - {h['name']}: {h['price']}")

    prompt = (
        "Estimate trip costs in Indian Rupees (INR) at typical prices. "
        "Reply with ONLY JSON in this shape:\n"
        f"{BUDGET_SCHEMA}\n\n"
        f"Trip: {trip['days']} days, {trip['nights']} nights, route "
        f"{' → '.join(trip['route'])}, from {trip.get('origin') or 'unknown origin'}.\n"
        f"Travelers: {trip['adults']} adults, {trip.get('children', 0)} children.\n"
        f"Preferences / hotel level: {trip.get('preferences') or 'not stated (assume mid-range)'}\n"
        f"User budget: {trip.get('budget') or 'not stated'}\n"
        f"Prices found in hotel search results: {hotel_prices or 'none'}\n"
        f"Flight data (may contain a fare): {str(state.get('flight_results', ''))[:1200]}\n\n"
        "Rules: use a price from the search data when one is present; otherwise give a "
        "realistic typical estimate. Use null only when you truly cannot estimate. "
        "These are numbers per traveler or per room, not totals."
    )

    data, calls = ask_json(
        "You estimate travel costs. Output JSON only.", prompt
    )

    cleaned = {}
    if data:
        for key in BUDGET_FIELDS:
            cleaned[key] = to_number(data.get(key))
        cleaned["notes"] = str(data.get("notes") or "")

    return {
        "budget": cleaned,
        "llm_calls": state.get("llm_calls", 0) + calls,
    }


def build_budget_table(trip, budget):
    days, nights, travelers = trip["days"], trip["nights"], trip["travelers"]
    rooms = max(1, math.ceil(trip["adults"] / 2))

    def per_day(key):
        v = budget.get(key)
        return v * days if v is not None else None

    room_total = None
    hotel_pp = None
    room_price = budget.get("hotel_double_room_per_night_inr")
    if room_price is not None:
        room_total = room_price * nights * rooms
        hotel_pp = room_total / travelers

    rows = [
        ("International flights", budget.get("international_flight_per_traveler_inr"),
         "Estimate; no bookable fare was verified"),
        ("Intercity transportation", budget.get("intercity_transport_per_traveler_inr"),
         "Estimate"),
        ("Local transportation", per_day("local_transport_per_traveler_per_day_inr"),
         f"Estimate x {days} days"),
        ("Accommodation", hotel_pp,
         f"Estimate: {inr(room_price)} per room-night x {nights} nights x {rooms} room(s), "
         f"split across {travelers} traveler(s)" if room_price is not None else "Not available"),
        ("Breakfast", per_day("breakfast_per_traveler_per_day_inr"), f"Estimate x {days} days"),
        ("Lunch", per_day("lunch_per_traveler_per_day_inr"), f"Estimate x {days} days"),
        ("Dinner", per_day("dinner_per_traveler_per_day_inr"), f"Estimate x {days} days"),
        ("Sightseeing and activities", per_day("sightseeing_per_traveler_per_day_inr"),
         f"Estimate x {days} days"),
        ("Miscellaneous", per_day("misc_per_traveler_per_day_inr"), f"Estimate x {days} days"),
    ]

    lines = [
        "| Category | Cost per traveler (INR) | Cost for all travelers (INR) | Notes |",
        "|---|---|---|---|",
    ]

    subtotal_pp = 0.0
    missing = False
    for name, per_person, note in rows:
        if per_person is None:
            missing = True
            lines.append(f"| {name} | Not available | Not available | {note if note != 'Estimate' else 'No reliable estimate'} |")
        else:
            subtotal_pp += per_person
            lines.append(
                f"| {name} | {inr(per_person)} | {inr(per_person * travelers)} | {note} |"
            )

    label = "PARTIAL ESTIMATE total" if missing else "Estimated total"
    lines.append(
        f"| **{label}** | **{inr(subtotal_pp)}** | **{inr(subtotal_pp * travelers)}** "
        f"| Sum of the rows above (rows marked 'Not available' are excluded) |"
    )

    text = "\n".join(lines)
    text += (
        "\n\n**All figures are estimates at typical price levels, not live quotes.** "
        f"{budget.get('notes', '')} "
        "Exclusions: visa fees, travel insurance, shopping, and anything not listed above."
    )

    if trip.get("budget"):
        text += (
            f"\n\nYour stated budget: {trip['budget']}. Compare it with the total above "
            "after you confirm real flight and hotel prices."
        )
    return text


# =========================
# Final Agent (assembly + checks)
# =========================

def split_sections(text, names):
    parts = re.split(r"\[\[(" + "|".join(names) + r")\]\]", text or "")
    sections = {}
    for i in range(1, len(parts) - 1, 2):
        body = parts[i + 1].strip()
        if body and parts[i] not in sections:
            sections[parts[i]] = body
    return sections


def build_summary(trip):
    lines = [f"- **Travelers:** {trip['adults']} adult(s)"
             + (f", {trip['children']} child(ren)" if trip.get("children") else "")
             + (f" (from {trip['origin']})" if trip.get("origin") else "")]
    lines.append(f"- **Duration:** {trip['days']} days / {trip['nights']} nights")
    if trip.get("start") and trip.get("end"):
        s, e = parse_iso(trip["start"]), parse_iso(trip["end"])
        lines.append(
            f"- **Dates:** {fmt_date(s)} ({WEEKDAYS[s.weekday()]}) → "
            f"{fmt_date(e)} ({WEEKDAYS[e.weekday()]})"
        )
    lines.append(f"- **Route:** {' → '.join(trip['route'])}")
    lines.append(
        "- **Nights per city:** "
        + ", ".join(f"{c} {n}" for c, n in zip(trip["route"], trip["alloc"]))
    )
    return "\n".join(lines)


def build_hotel_table(trip, hotels):
    lines = [
        "| City | Nights | Hotels found in search results | Price stated in source | Link |",
        "|---|---|---|---|---|",
    ]
    for city, nights in zip(trip["route"], trip["alloc"]):
        items = hotels.get(city, [])
        if items:
            for i, h in enumerate(items):
                lines.append(
                    f"| {city if i == 0 else ''} | {nights if i == 0 else ''} | {h['name']} "
                    f"| {h['price'] or 'Not stated'} | {h['url'] or '-'} |"
                )
        else:
            lines.append(
                f"| {city} | {nights} | No specific hotel found in the search results "
                f"| - | Search Booking.com / Agoda / Google Hotels |"
            )
    return "\n".join(lines)


def validate_answer(answer, trip):
    problems = []
    headers = re.findall(r"^### Day (\d+)\b", answer, flags=re.MULTILINE)
    found = [int(h) for h in headers]
    if found != list(range(1, trip["days"] + 1)):
        problems.append(f"Day headers {found} do not match 1..{trip['days']}.")
    return problems


def final_agent(state: TravelState):
    trip = state["trip"]
    warnings = list(state.get("warnings", []))
    hotels = state.get("hotels", {})

    prompt = f"""
Write three short sections for a travel plan. Use exactly these markers:

[[FLIGHTS]]
[[TIPS]]
[[RECOMMENDATIONS]]

TRIP: {trip['days']} days / {trip['nights']} nights, {trip['travelers']} traveler(s),
route {' → '.join(trip['route'])}, from {trip.get('origin') or 'unknown'}.
Dates: {trip.get('start') or 'not given'} to {trip.get('end') or 'not given'}.
PREFERENCES: {trip.get('preferences') or 'none stated'}

FLIGHT SEARCH RESULTS:
{str(state.get('flight_results', ''))[:3500]}

DATA WARNINGS:
{chr(10).join('- ' + w for w in warnings) or '- none'}

[[FLIGHTS]] rules:
- Summarise only what the records actually show (airline, flight number, times).
- Do not invent flight numbers, times or fares.
- If records look like flight-status data, are in the past, are duplicated, or are
  missing for the return leg, say so plainly and say they are NOT bookable options.
- Tell the traveller to check live fares on the airline site, Google Flights or Skyscanner.
- Mention both the outbound and the return leg.

[[TIPS]] rules:
- 6-8 practical tips for this destination and season (visa, money, SIM, transport
  cards, etiquette, weather, safety).
- Visa and passport rules: do NOT state exact rules. Say to confirm them on the
  official embassy or government website.
- Do not recommend a travel pass unless the route clearly needs one; if you mention
  one, say the price must be compared first.
- No exact entry fees or opening hours.

[[RECOMMENDATIONS]] rules:
- 4-6 concrete next steps (confirm flights, book hotels, documents, insurance, etc.).
- Mention hotels only if they were found in the search results.
- Do not assume this is the traveller's first trip.

Keep everything concise and finish every sentence.
""".strip()

    text = ask(
        llm,
        "You write accurate, concise travel advice and never fabricate facts.",
        prompt,
    )
    sections = split_sections(text, ["FLIGHTS", "TIPS", "RECOMMENDATIONS"])

    flights_text = sections.get(
        "FLIGHTS",
        "Flight details could not be summarised. Please check live fares on the "
        "airline website, Google Flights or Skyscanner.",
    )
    tips_text = sections.get(
        "TIPS", "Check visa rules, travel insurance, local transport and weather before you go."
    )
    reco_text = sections.get(
        "RECOMMENDATIONS", "Confirm flights, book accommodation and prepare your documents."
    )

    notes = ""
    if warnings or trip.get("assumptions"):
        notes = "\n\n**Notes about this plan:**\n" + "\n".join(
            f"- {n}" for n in warnings + trip.get("assumptions", [])
        )

    answer = "\n\n".join([
        "# ✦ TripWeaver AI",
        "## 1. Trip Summary\n" + build_summary(trip) + notes,
        "## 2. Flight Information\n" + flights_text,
        "## 3. Hotel Suggestions\n" + build_hotel_table(trip, hotels),
        "## 4. Day-by-Day Itinerary\n\n" + state.get("itinerary", ""),
        "## 5. Estimated Budget\n" + build_budget_table(trip, state.get("budget", {})),
        "## 6. Important Travel Tips\n" + tips_text,
        "## 7. Final Recommendations\n" + reco_text,
    ])

    problems = validate_answer(answer, trip)
    if problems:
        print("\nVALIDATION WARNING:", *problems, sep="\n- ")
    else:
        print("\nValidation passed: day count and headers are correct.")

    return {
        "final_answer": answer,
        "warnings": warnings + problems,
        "messages": [AIMessage(content=answer)],
        "llm_calls": state.get("llm_calls", 0) + 1,
    }


# =========================
# Build Graph
# =========================

graph = StateGraph(TravelState)

graph.add_node("plan_agent", plan_agent)
graph.add_node("flight_agent", flight_agent)
graph.add_node("hotel_agent", hotel_agent)
graph.add_node("itinerary_agent", itinerary_agent)
graph.add_node("budget_agent", budget_agent)
graph.add_node("final_agent", final_agent)

graph.add_edge(START, "plan_agent")
graph.add_conditional_edges(
    "plan_agent", after_plan, {"stop": END, "go": "flight_agent"}
)
graph.add_edge("flight_agent", "hotel_agent")
graph.add_edge("hotel_agent", "itinerary_agent")
graph.add_edge("itinerary_agent", "budget_agent")
graph.add_edge("budget_agent", "final_agent")
graph.add_edge("final_agent", END)


# =========================
# PostgreSQL Checkpointer
# =========================

DATABASE_URL = get_database_url()

db_pool = ConnectionPool(
    conninfo=DATABASE_URL,
    min_size=1,
    max_size=5,
    kwargs={
        "autocommit": True,
        "row_factory": dict_row,
        "prepare_threshold": 0,
    },
    open=False,
)

db_pool.open(wait=True)

checkpointer = PostgresSaver(db_pool)
checkpointer.setup()

travel_graph = graph.compile(checkpointer=checkpointer)


# =========================
# Function for FastAPI
# =========================

def run_travel_agent(user_input: str, thread_id: str | None = None):

    if not thread_id:
        thread_id = f"user_{uuid.uuid4().hex}"

    config = {"configurable": {"thread_id": thread_id}}

    result = travel_graph.invoke(
        {
            "messages": [HumanMessage(content=user_input)],
            "user_query": user_input,
            "trip": {},
            "flight_results": "",
            "hotel_results": "",
            "hotels": {},
            "itinerary": "",
            "budget": {},
            "final_answer": "",
            "warnings": [],
            "llm_calls": 0,
        },
        config=config,
    )

    return {
        "thread_id": thread_id,
        "answer": result.get("final_answer") or result["messages"][-1].content,
        "flight_results": result.get("flight_results", ""),
        "hotel_results": result.get("hotel_results", ""),
        "itinerary": result.get("itinerary", ""),
        "warnings": result.get("warnings", []),
        "llm_calls": result.get("llm_calls", 0),
    }
