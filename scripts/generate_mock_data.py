"""Deterministic mock-world generator.

Run with::

    uv run python scripts/generate_mock_data.py

The seed is fixed in code. Re-running the script must produce byte-identical
JSON files (enforced by ``tests/test_data.py``).
"""

from __future__ import annotations

import hashlib
import json
import math
import random
from datetime import date
from pathlib import Path

SEED = "trip-planner-v1"
PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"

INTERESTS = ["food", "history", "nature", "nightlife", "art", "wellness", "family"]

DESTINATIONS = [
    # id, name, country, lat, lon, cost_tier, size
    ("lisbon", "Lisbon", "Portugal", 38.72, -9.14, 2, "large"),
    ("barcelona", "Barcelona", "Spain", 41.39, 2.17, 3, "large"),
    ("rome", "Rome", "Italy", 41.90, 12.50, 3, "large"),
    ("paris", "Paris", "France", 48.86, 2.35, 4, "large"),
    ("berlin", "Berlin", "Germany", 52.52, 13.40, 3, "large"),
    ("prague", "Prague", "Czechia", 50.08, 14.44, 2, "large"),
    ("athens", "Athens", "Greece", 37.98, 23.73, 2, "large"),
    ("istanbul", "Istanbul", "Turkey", 41.01, 28.98, 2, "large"),
    ("cairo", "Cairo", "Egypt", 30.04, 31.24, 1, "large"),
    ("marrakech", "Marrakech", "Morocco", 31.63, -8.00, 1, "medium"),
    ("dubai", "Dubai", "United Arab Emirates", 25.20, 55.27, 4, "large"),
    ("tokyo", "Tokyo", "Japan", 35.68, 139.69, 4, "large"),
    ("bangkok", "Bangkok", "Thailand", 13.76, 100.50, 1, "large"),
    ("singapore", "Singapore", "Singapore", 1.35, 103.82, 3, "large"),
    ("denpasar", "Denpasar (Bali)", "Indonesia", -8.65, 115.22, 1, "medium"),
    ("seoul", "Seoul", "South Korea", 37.57, 126.98, 3, "large"),
    ("new-york", "New York", "United States", 40.71, -74.01, 4, "large"),
    ("mexico-city", "Mexico City", "Mexico", 19.43, -99.13, 2, "large"),
    ("lima", "Lima", "Peru", -12.05, -77.04, 1, "large"),
    ("cape-town", "Cape Town", "South Africa", -33.92, 18.42, 2, "large"),
    ("nairobi", "Nairobi", "Kenya", -1.29, 36.82, 1, "medium"),
    ("reykjavik", "Reykjavik", "Iceland", 64.15, -21.94, 4, "medium"),
    ("sintra", "Sintra", "Portugal", 38.80, -9.39, 2, "small"),
    ("hallstatt", "Hallstatt", "Austria", 47.56, 13.65, 3, "small"),
    ("chefchaouen", "Chefchaouen", "Morocco", 35.17, -5.27, 1, "small"),
]

ORIGINS = [
    ("cairo", "Cairo", 30.04, 31.24),
    ("london", "London", 51.51, -0.13),
    ("dubai", "Dubai", 25.20, 55.27),
    ("new-york", "New York", 40.71, -74.01),
    ("berlin", "Berlin", 52.52, 13.40),
    ("istanbul", "Istanbul", 41.01, 28.98),
    ("singapore", "Singapore", 1.35, 103.82),
    ("mumbai", "Mumbai", 19.08, 72.88),
    ("toronto", "Toronto", 43.65, -79.38),
    ("paris", "Paris", 48.86, 2.35),
]

COST_TIERS = {
    "1": {"label": "budget", "daily_food_transport_usd": 35.0, "hotel_base": 55.0},
    "2": {"label": "moderate", "daily_food_transport_usd": 55.0, "hotel_base": 85.0},
    "3": {"label": "premium", "daily_food_transport_usd": 80.0, "hotel_base": 125.0},
    "4": {"label": "luxury", "daily_food_transport_usd": 120.0, "hotel_base": 190.0},
}

HOTEL_ADJECTIVES = [
    "Amber", "Azure", "Bramble", "Cedar", "Cobalt", "Copper", "Coral", "Crimson",
    "Dune", "Ember", "Fern", "Fig", "Golden", "Harbor", "Indigo", "Ivory",
    "Juniper", "Lantern", "Linden", "Marble", "Meadow", "Meridian", "Mosaic",
    "Olive", "Opal", "Palm", "Pearl", "Pine", "Quartz", "Saffron", "Sage",
    "Sandstone", "Silver", "Sparrow", "Sunset", "Terra", "Velvet", "Willow",
]
HOTEL_NOUNS = [
    "House", "Court", "Gardens", "Residence", "Inn", "Suites", "Hotel", "Lodge",
    "Rooms", "Terrace", "Yard", "Place", "Retreat", "Commons", "Loft",
]
AREAS = [
    "Old Town", "City Center", "Waterfront", "Museum District", "Riverside",
    "Business District", "Hilltop", "Market Quarter", "Station Quarter",
]

ACTIVITY_TEMPLATES = {
    "food": [
        ("{city} Street Food Walk", 90, 28, False),
        ("Old Market Tasting Tour", 120, 42, False),
        ("Hands-on Pasta Workshop", 150, 55, True),
        ("Rooftop Dinner with a View", 120, 68, False),
        ("Neighborhood Bakery Crawl", 90, 26, False),
        ("Spice Market Cooking Class", 180, 62, True),
    ],
    "history": [
        ("{city} Old Quarter Walking Tour", 120, 22, False),
        ("Ancient Fortress Visit", 150, 30, False),
        ("National History Museum", 120, 18, True),
        ("Archaeological Site at Dawn", 90, 25, False),
        ("Royal Palace and Gardens", 150, 32, True),
        ("Hidden Alleys Heritage Walk", 120, 20, False),
    ],
    "nature": [
        ("Coastal Cliffs Hike", 240, 35, False),
        ("Botanical Garden Stroll", 90, 12, False),
        ("Sunrise Viewpoint Trek", 180, 24, False),
        ("River Kayak Session", 150, 48, False),
        ("Forest and Waterfall Trail", 210, 30, False),
        ("Urban Park Picnic", 90, 15, False),
    ],
    "nightlife": [
        ("Live Music in the Old Town", 120, 30, True),
        ("Rooftop Bar Hop", 180, 45, False),
        ("Local Jazz Cellar", 120, 28, True),
        ("Night Market and Neon Walk", 150, 20, False),
        ("Sunset Cocktail Cruise", 120, 52, False),
    ],
    "art": [
        ("Contemporary Art Gallery", 90, 16, True),
        ("Street Art Mural Tour", 120, 22, False),
        ("Ceramics Studio Visit", 120, 34, True),
        ("Photography Museum", 90, 14, True),
        ("Textile and Craft Workshop", 150, 40, True),
        ("Design District Walk", 120, 18, False),
    ],
    "wellness": [
        ("Traditional Hammam Ritual", 120, 55, True),
        ("Sunrise Yoga by the Water", 90, 20, False),
        ("Thermal Baths Afternoon", 150, 48, True),
        ("Herbal Tea and Meditation", 90, 24, True),
        ("Forest Bathing Walk", 120, 26, False),
    ],
    "family": [
        ("Interactive Science Museum", 120, 22, True),
        ("City Zoo Morning", 180, 28, False),
        ("Miniature Train Ride", 60, 12, False),
        ("Puppet Theater Show", 90, 16, True),
        ("Aquarium Visit", 120, 26, True),
        ("Scavenger Hunt in the Old Town", 120, 15, False),
    ],
}

EVENT_TEMPLATES = [
    ("Spring Lantern Festival", 3, 9),
    ("Harvest Food Fair", 9, 7),
    ("Summer Music Week", 6, 8),
    ("Winter Lights Festival", 12, 6),
    ("Film and Arts Week", 10, 7),
]


def rng_for(key: str) -> random.Random:
    digest = hashlib.sha256(f"{SEED}:{key}".encode()).hexdigest()
    return random.Random(int(digest[:16], 16))


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(a))


CLIMATE_ZONES = {
    "desert": {"base": 30.0, "amplitude": 8.0, "rain": 0.03},
    "tropical": {"base": 31.0, "amplitude": 2.0, "rain": 0.35},
    "mediterranean": {"base": 21.0, "amplitude": 7.0, "rain": 0.20},
    "temperate": {"base": 15.0, "amplitude": 9.0, "rain": 0.33},
    "subarctic": {"base": 7.0, "amplitude": 5.0, "rain": 0.40},
    "coastal": {"base": 21.0, "amplitude": 3.0, "rain": 0.10},
}

DESTINATION_ZONES = {
    "lisbon": "mediterranean",
    "barcelona": "mediterranean",
    "rome": "mediterranean",
    "paris": "temperate",
    "berlin": "temperate",
    "prague": "temperate",
    "athens": "mediterranean",
    "istanbul": "mediterranean",
    "cairo": "desert",
    "marrakech": "desert",
    "dubai": "desert",
    "tokyo": "temperate",
    "bangkok": "tropical",
    "singapore": "tropical",
    "denpasar": "tropical",
    "seoul": "temperate",
    "new-york": "temperate",
    "mexico-city": "temperate",
    "lima": "coastal",
    "cape-town": "mediterranean",
    "nairobi": "tropical",
    "reykjavik": "subarctic",
    "sintra": "mediterranean",
    "hallstatt": "temperate",
    "chefchaouen": "mediterranean",
}


def generate_climate(lat: float, key: str) -> list[dict]:
    rng = rng_for(f"climate:{key}")
    abs_lat = abs(lat)
    zone = CLIMATE_ZONES[DESTINATION_ZONES[key]]
    base = zone["base"]
    amplitude = zone["amplitude"]
    peak = 7 if lat >= 0 else 1
    months = []
    for month in range(1, 13):
        seasonal = math.cos(2 * math.pi * (month - peak) / 12.0)
        avg_high = base + amplitude * seasonal + rng.uniform(-1.2, 1.2)
        avg_low = avg_high - (5.5 + abs_lat * 0.06) + rng.uniform(-0.8, 0.8)
        rainy = zone["rain"] - 0.10 * seasonal + rng.uniform(-0.04, 0.04)
        rainy = max(0.02, min(0.75, rainy))
        months.append(
            {
                "month": month,
                "avg_high_c": round(avg_high, 1),
                "avg_low_c": round(avg_low, 1),
                "rainy_day_share": round(rainy, 2),
            }
        )
    return months


def generate_destinations() -> dict:
    destinations = []
    for dest_id, name, country, lat, lon, tier, size in DESTINATIONS:
        destinations.append(
            {
                "id": dest_id,
                "name": name,
                "country": country,
                "lat": lat,
                "lon": lon,
                "cost_tier": tier,
                "size": size,
                "daily_food_transport_usd": COST_TIERS[str(tier)]["daily_food_transport_usd"],
            }
        )
    return {
        "seed": SEED,
        "cost_tiers": COST_TIERS,
        "origins": [
            {"id": oid, "name": name, "lat": lat, "lon": lon}
            for oid, name, lat, lon in ORIGINS
        ],
        "destinations": destinations,
    }


def generate_flights() -> dict:
    routes = []
    for origin_id, _, olat, olon in ORIGINS:
        for dest_id, _, _, dlat, dlon, _tier, _size in DESTINATIONS:
            if origin_id == dest_id:
                continue
            rng = rng_for(f"flight:{origin_id}:{dest_id}")
            distance = haversine_km(olat, olon, dlat, dlon)
            if distance < 1500:
                per_km = 0.09
            elif distance < 5000:
                per_km = 0.07
            else:
                per_km = 0.055
            base = 85.0 + distance * per_km + rng.uniform(-25.0, 25.0)
            stops = 1 if distance > 6000 and rng.random() < 0.55 else 0
            duration = int(distance / 12.0) + 55 + (110 if stops else 0)
            routes.append(
                {
                    "id": f"{origin_id}-{dest_id}",
                    "origin": origin_id,
                    "destination": dest_id,
                    "distance_km": round(distance, 1),
                    "duration_min": duration,
                    "stops": stops,
                    "base_price_usd": round(base, 2),
                }
            )
    return {"seed": SEED, "routes": routes}


def generate_hotels() -> dict:
    hotels = []
    for dest_id, _name, _country, _lat, _lon, tier, size in DESTINATIONS:
        count = 6 if size == "small" else 10
        tier_base = COST_TIERS[str(tier)]["hotel_base"]
        for index in range(count):
            rng = rng_for(f"hotel:{dest_id}:{index}")
            stars = rng.choice([2, 2, 3, 3, 3, 4, 4, 5])
            price = tier_base * (0.55 + 0.30 * stars) + rng.uniform(-12, 18)
            hotel_name = f"{rng.choice(HOTEL_ADJECTIVES)} {rng.choice(HOTEL_NOUNS)}"
            hotels.append(
                {
                    "id": f"{dest_id}-h{index:02d}",
                    "destination": dest_id,
                    "name": hotel_name,
                    "stars": stars,
                    "rating": round(rng.uniform(3.4, 4.9), 1),
                    "base_price_usd": round(max(28.0, price), 2),
                    "area": rng.choice(AREAS),
                    "rooms_total": rng.randint(18, 80),
                    "lat": round(_lat + rng.uniform(-0.025, 0.025), 5),
                    "lon": round(_lon + rng.uniform(-0.03, 0.03), 5),
                }
            )
    return {"seed": SEED, "hotels": hotels}


def generate_activities() -> dict:
    activities = []
    for dest_id, name, _country, lat, lon, tier, size in DESTINATIONS:
        count = 6 if size == "small" else 25
        categories = list(INTERESTS)
        for index in range(count):
            item_rng = rng_for(f"activity:{dest_id}:{index}")
            category = categories[index % len(categories)]
            templates = ACTIVITY_TEMPLATES[category]
            title, duration, price, indoor = item_rng.choice(templates)
            title = title.format(city=name)
            open_hour = item_rng.choice([8, 9, 10, 11])
            close_hour = item_rng.choice([17, 18, 19, 20, 21, 22])
            closed_weekday = 0 if category in {"history", "art"} and item_rng.random() < 0.6 else None
            if item_rng.random() < 0.18:
                closed_weekday = item_rng.randint(1, 6)
            price_multiplier = {1: 0.8, 2: 1.0, 3: 1.25, 4: 1.6}[tier]
            activities.append(
                {
                    "id": f"{dest_id}-a{index:02d}",
                    "destination": dest_id,
                    "name": title,
                    "category": category,
                    "price_usd": round(price * price_multiplier, 2),
                    "duration_min": duration,
                    "indoor": indoor,
                    "rating": round(item_rng.uniform(3.6, 4.9), 1),
                    "open_hour": open_hour,
                    "close_hour": close_hour,
                    "closed_weekday": closed_weekday,
                    "lat": round(lat + item_rng.uniform(-0.035, 0.035), 5),
                    "lon": round(lon + item_rng.uniform(-0.045, 0.045), 5),
                }
            )
    return {"seed": SEED, "activities": activities}


def generate_events() -> dict:
    events = []
    for dest_id, _name, _country, _lat, _lon, _tier, size in DESTINATIONS:
        rng = rng_for(f"events:{dest_id}")
        count = 1 if size == "small" else 2
        used = set()
        for index in range(count):
            title, month, days = rng.choice(EVENT_TEMPLATES)
            while (month, title) in used:
                title, month, days = rng.choice(EVENT_TEMPLATES)
            used.add((month, title))
            start_day = rng.randint(3, 22)
            events.append(
                {
                    "id": f"{dest_id}-e{index:02d}",
                    "destination": dest_id,
                    "name": f"{_name} {title}",
                    "start_date": date(2026, month, start_day).isoformat(),
                    "days": days,
                    "price_multiplier": 1.6,
                }
            )
    return {"seed": SEED, "events": events}


def write_json(name: str, payload: dict) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    path = DATA_DIR / name
    with path.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, sort_keys=True)
        handle.write("\n")


def main() -> None:
    write_json("destinations.json", generate_destinations())
    write_json("flights.json", generate_flights())
    write_json("hotels.json", generate_hotels())
    write_json("activities.json", generate_activities())
    write_json("events.json", generate_events())
    climate = {
        "seed": SEED,
        "climate": {
            dest_id: generate_climate(lat, dest_id)
            for dest_id, _name, _country, lat, _lon, _tier, _size in DESTINATIONS
        },
    }
    write_json("climate.json", climate)
    print(f"Wrote mock data to {DATA_DIR}")


if __name__ == "__main__":
    main()
