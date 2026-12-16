
import os
import json
import requests
from collections import Counter

TOKEN = os.environ["NOTION_TOKEN"]
DATA_SOURCE_ID = os.environ["BOOKS_DATA_SOURCE_ID"]

HEADERS = {
    "Authorization": f"Bearer {TOKEN}",
    "Notion-Version": "2025-09-03",
    "Content-Type": "application/json",
}

BASE = "https://api.notion.com/v1"


def api_get(path):
    response = requests.get(
        BASE + path, headers=HEADERS, timeout=30
    )
    response.raise_for_status()
    return response.json()


def api_post(path, payload):
    response = requests.post(
        BASE + path, headers=HEADERS,
        json=payload, timeout=30
    )
    response.raise_for_status()
    return response.json()


def get_all_pages():
    pages = []
    payload = {"page_size": 100}

    while True:
        result = api_post(
            f"/data_sources/{DATA_SOURCE_ID}/query", payload
        )
        pages.extend(result["results"])

        if not result.get("has_more"):
            break

        payload["start_cursor"] = result["next_cursor"]

    return pages


def main():
    schema = api_get(f"/data_sources/{DATA_SOURCE_ID}")
    pages = get_all_pages()

    print("\n=== BOOKS DATABASE DIAGNOSTICS ===")
    print("Total records:", len(pages))

    print("\n=== DATABASE PROPERTIES ===")

    properties = schema.get("properties", {})

    for name, prop in properties.items():
        print(f"\n{name}")
        print("  Type:", prop.get("type"))

        prop_type = prop.get("type")

        if prop_type in ("select", "status", "multi_select"):
            options = prop.get(prop_type, {}).get("options", [])
            print("  Options:", [
                {"name": o["name"], "color": o.get("color")}
                for o in options
            ])

    print("\n=== VALUE COUNTS ===")

    for name, prop in properties.items():
        prop_type = prop.get("type")

        if prop_type not in ("select", "status", "multi_select"):
            continue

        counts = Counter()

        for page in pages:
            value = page.get("properties", {}).get(name, {})
            selected = value.get(prop_type)

            if prop_type == "multi_select":
                names = [x["name"] for x in (selected or [])]
            else:
                names = [selected["name"]] if selected else ["(empty)"]

            counts.update(names)

        print(f"\n{name}:")
        for value, count in counts.most_common():
            print(f"  {value}: {count}")

    print("\n=== NUMBER PROPERTY STATISTICS ===")

    for name, prop in properties.items():
        if prop.get("type") != "number":
            continue

        values = []

        for page in pages:
            value = page.get("properties", {}).get(name, {})
            number = value.get("number")
            if number is not None:
                values.append(number)

        if values:
            print(f"\n{name}:")
            print("  Filled:", len(values))
            print("  Min:", min(values))
            print("  Max:", max(values))
            print("  Sum:", sum(values))
            print("  Average:", round(sum(values) / len(values), 2))

    print("\n=== DATE PROPERTY COVERAGE ===")

    for name, prop in properties.items():
        if prop.get("type") != "date":
            continue

        filled = sum(
            1 for page in pages
            if page.get("properties", {}).get(name, {})
              .get("date")
        )
        print(f"{name}: {filled}/{len(pages)}")

    print("\n=== DIAGNOSTICS COMPLETE ===")


if __name__ == "__main__":
    main()
