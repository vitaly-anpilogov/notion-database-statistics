import os
import json
from datetime import datetime, timezone

import requests

NOTION_TOKEN = os.environ["NOTION_TOKEN"]
DATA_SOURCE_ID = os.environ["DATA_SOURCE_ID"]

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

def get_all_records():
    url = f"https://api.notion.com/v1/data_sources/{DATA_SOURCE_ID}/query"
    records = []
    payload = {"page_size": 100}

    while True:
        response = requests.post(
            url, headers=HEADERS, json=payload, timeout=30
        )
        response.raise_for_status()
        data = response.json()

        records.extend(data["results"])

        if not data.get("has_more"):
            break

        payload["start_cursor"] = data["next_cursor"]

    return records


def main():
    records = get_all_records()

    status_counts = {}
    status_colors = {}

    for record in records:
        status_property = record.get("properties", {}).get("Status", {})
        status_data = status_property.get("status")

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

    for name, count in status_counts.items():
        statuses.append({
            "name": name,
            "count": count,
            "percent": round(count / total * 100, 1) if total else 0,
            "color": status_colors[name],
        })

    stats = {
        "total": total,
        "statuses": statuses,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }

    os.makedirs("public", exist_ok=True)

    with open("public/stats.json", "w", encoding="utf-8") as file:
        json.dump(stats, file, ensure_ascii=False, indent=2)

    print(json.dumps(stats, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
