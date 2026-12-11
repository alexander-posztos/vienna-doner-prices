# Discovers Vienna doner/kebab places via Google Places API (New) using recursive
# quadtree tiling to bypass the 60-result-per-query cap, and writes scraping/restaurants.json.
import json
import math
import os
import re
import time
import urllib.parse
from pathlib import Path

import requests

VIENNA_BBOX = (48.110, 16.170, 48.330, 16.580)  # south, west, north, east
STRONG_TERMS = ("döner", "kebab", "kebap", "dürüm", "döner kebab", "shawarma")
BROAD_TERMS = ("türkisches restaurant", "imbiss", "halal restaurant")
DONER_FOOD_KEYWORDS = (
    "döner", "doner", "kebap", "kebab", "dürüm", "durum",
    "shawarma", "shoarma", "lahmacun", "pide",
)
BRAND_RE = re.compile(r"\b(istanbul|anatolia|anadolu|bosporus|kervan|efendi)\b", re.I)
DONER_TYPES = {"turkish_restaurant", "middle_eastern_restaurant"}

TEXT_SEARCH_URL = "https://places.googleapis.com/v1/places:searchText"
DETAILS_URL = "https://places.googleapis.com/v1/places/{place_id}"
SEARCH_MASK = (
    "places.id,places.displayName,places.formattedAddress,places.location,"
    "places.primaryType,places.types,nextPageToken"
)
DETAILS_MASK = "id,displayName,rating,userRatingCount,formattedAddress,location"


def api_call(method, url, api_key, field_mask, body=None):
    headers = {
        "Content-Type": "application/json",
        "X-Goog-Api-Key": api_key,
        "X-Goog-FieldMask": field_mask,
    }
    for attempt in range(4):
        try:
            resp = requests.request(method, url, headers=headers, json=body, timeout=30)
        except requests.RequestException:
            time.sleep((2 ** attempt) + 0.5)
            continue
        if resp.status_code == 200:
            return resp.json()
        if resp.status_code in (429, 500, 502, 503, 504):
            time.sleep((2 ** attempt) + 0.5)
            continue
        return None
    return None


def search_tile(tile, term, api_key):
    south, west, north, east = tile
    out, token = [], None
    for _ in range(3):
        body = {
            "textQuery": f"{term} Wien",
            "pageSize": 20,
            "locationRestriction": {
                "rectangle": {
                    "low": {"latitude": south, "longitude": west},
                    "high": {"latitude": north, "longitude": east},
                }
            },
        }
        if token:
            body["pageToken"] = token
        data = api_call("POST", TEXT_SEARCH_URL, api_key, SEARCH_MASK, body)
        if data is None:
            break
        out.extend(data.get("places", []))
        token = data.get("nextPageToken")
        time.sleep(0.2)
        if not token:
            break
        time.sleep(0.5)
    return out


def quadtree_sweep(bbox, api_key, saturation=55, min_width_m=400.0, max_depth=7):
    """Recursively split any tile that nears the 60-result cap into four quadrants."""
    found = {}
    terms = STRONG_TERMS + BROAD_TERMS

    def recurse(tile, depth):
        south, west, north, east = tile
        peak = 0
        for term in terms:
            hits = search_tile(tile, term, api_key)
            peak = max(peak, len(hits))
            for p in hits:
                pid = p.get("id")
                if not pid:
                    continue
                loc = p.get("location") or {}
                lat, lng = loc.get("latitude"), loc.get("longitude")
                if lat is not None and not (south <= lat <= north and west <= lng <= east):
                    continue
                rec = found.setdefault(pid, {
                    "id": pid,
                    "name": (p.get("displayName") or {}).get("text", ""),
                    "lat": lat,
                    "lng": lng,
                    "address": p.get("formattedAddress", ""),
                    "types": set(p.get("types", [])) | ({p["primaryType"]} if p.get("primaryType") else set()),
                    "terms": set(),
                })
                rec["terms"].add(term)

        midlat, midlng = (south + north) / 2, (west + east) / 2
        width_m = (east - west) * 111_320 * math.cos(math.radians(midlat))
        height_m = (north - south) * 111_320
        if peak >= saturation and depth < max_depth and width_m > min_width_m and height_m > min_width_m:
            for sub in (
                (south, west, midlat, midlng),
                (south, midlng, midlat, east),
                (midlat, west, north, midlng),
                (midlat, midlng, north, east),
            ):
                recurse(sub, depth + 1)

    recurse(bbox, 0)
    return found


def keep_place(rec):
    if rec["terms"] & set(STRONG_TERMS):
        return True
    name = rec["name"].lower()
    return (
        any(k in name for k in DONER_FOOD_KEYWORDS)
        or bool(BRAND_RE.search(name))
        or bool(rec["types"] & DONER_TYPES)
    )


def extract_district(address):
    for m in re.finditer(r"\b(1[0-2][0-9]0)\b", address or ""):
        if 1010 <= int(m.group(1)) <= 1230:
            return m.group(1)
    return None


def main():
    api_key = os.environ["GOOGLE_MAPS_API_KEY"]
    places = quadtree_sweep(VIENNA_BBOX, api_key)

    restaurants = []
    for pid, rec in places.items():
        if not keep_place(rec):
            continue
        details = api_call("GET", DETAILS_URL.format(place_id=pid), api_key, DETAILS_MASK) or {}
        address = rec["address"] or details.get("formattedAddress", "")
        loc = details.get("location") or {}
        restaurants.append({
            "name": rec["name"],
            "url": f"https://www.google.com/maps/place/?q=place_id:{urllib.parse.quote(pid)}",
            "overall_review": details.get("rating"),
            "longitude": rec["lng"] if rec["lng"] is not None else loc.get("longitude"),
            "latitude": rec["lat"] if rec["lat"] is not None else loc.get("latitude"),
            "district": extract_district(address),
            "full_address": address,
        })

    out = Path(__file__).parent / "restaurants.json"
    out.write_text(json.dumps(restaurants, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Wrote {len(restaurants)} restaurants to {out}")


if __name__ == "__main__":
    main()
