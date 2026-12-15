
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

    wanted = 0

    for record in records:
        status = record.get("properties", {}).get("Status", {})
        status_value = status.get("status", {}).get("name")

        if status_value == "Хочу!":
            wanted += 1

    total = len(records)

    stats = {
        "total": total,
        "wanted": wanted,
        "wanted_percent": round(wanted / total * 100, 1) if total else 0,
        "other": total - wanted,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }

    os.makedirs("public", exist_ok=True)

    with open("public/stats.json", "w", encoding="utf-8") as file:
        json.dump(stats, file, ensure_ascii=False, indent=2)

    print(json.dumps(stats, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
