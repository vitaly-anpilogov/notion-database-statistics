import os
import json
from datetime import datetime, timezone

import requests

NOTION_TOKEN = os.environ["NOTION_TOKEN"]
WISHLIST_DATA_SOURCE_ID = os.environ["DATA_SOURCE_ID"]
COUNTRIES_DATA_SOURCE_ID = os.environ["COUNTRIES_DATA_SOURCE_ID"]

HEADERS = {
    "Authorization": f"Bearer {NOTION_TOKEN}",
    "Notion-Version": "2025-09-03",
    "Content-Type": "application/json",
}

COLORS = {
    "gray": "#9CA3AF",
    "brown": "#A87955",
    "orange": "#E58B45",
    "yellow": "#D6A83D",
    "green": "#399B78",
    "blue": "#4D86C6",
    "purple": "#9270C5",
    "pink": "#D77FA6",
    "red": "#D46B65",
}


def get_all_records(data_source_id):
    url = f"https://api.notion.com/v1/data_sources/{data_source_id}/query"
    records = []
    payload = {"page_size": 100}

    while True:
        response = requests.post(url, headers=HEADERS, json=payload, timeout=30)
        response.raise_for_status()
        data = response.json()
        records.extend(data["results"])

        if not data.get("has_more"):
            break

        payload["start_cursor"] = data["next_cursor"]

    return records


def build_stats(records, property_name, property_type):
    status_counts = {}
    status_colors = {}

    for record in records:
        status_property = record.get("properties", {}).get(property_name, {})
        status_data = status_property.get(property_type)

        if status_data:
            name = status_data.get("name", "Без статуса")
            color = status_data.get("color", "gray")
        else:
            name = "Без статуса"
            color = "gray"

        status_counts[name] = status_counts.get(name, 0) + 1
        status_colors[name] = COLORS.get(color, "#9CA3AF")

    total = len(records)
    statuses = []

    # Keep Countries statuses in the agreed semantic order.
    preferred_order = ["Visited", "Wishlist", "No plans", "Без статуса"]
    names = [name for name in preferred_order if name in status_counts]
    names.extend(name for name in status_counts if name not in names)

    for name in names:
        count = status_counts[name]
        statuses.append({
            "name": name,
            "count": count,
            "percent": round(count / total * 100, 1) if total else 0,
            "color": status_colors[name],
        })

    return {
        "total": total,
        "statuses": statuses,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }


def write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as file:
        json.dump(data, file, ensure_ascii=False, indent=2)


def main():
    # Existing Wishlist dashboard: keep its current property and output unchanged.
    wishlist_records = get_all_records(WISHLIST_DATA_SOURCE_ID)
    wishlist_stats = build_stats(wishlist_records, "Status", "status")
    write_json("public/stats.json", wishlist_stats)

    # New Countries dashboard: read the new Select property.
    countries_records = get_all_records(COUNTRIES_DATA_SOURCE_ID)
    countries_stats = build_stats(countries_records, "Travel status", "select")
    write_json("public/countries/stats.json", countries_stats)

    print("=== WISHLIST DASHBOARD ===")
    print(json.dumps(wishlist_stats, ensure_ascii=False, indent=2))
    print("=== COUNTRIES DASHBOARD ===")
    print(json.dumps(countries_stats, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
