import json
import os
import sys
import time
import requests
from collections import Counter

NOTION_TOKEN = os.environ["NOTION_TOKEN"]
DATA_SOURCE_ID = os.environ["COUNTRIES_DATA_SOURCE_ID"]
APPLY_CHANGES = os.getenv("APPLY_CHANGES", "false").lower() == "true"
MAPPING_FILE = os.getenv("MAPPING_FILE", "countries_travel_status_mapping.json")

NOTION_VERSION = "2025-09-03"
BASE_URL = "https://api.notion.com/v1"
PROPERTY_NAME = "Travel status"
STATUS_OPTIONS = ["Visited", "Wishlist", "No plans"]

HEADERS = {
    "Authorization": f"Bearer {NOTION_TOKEN}",
    "Notion-Version": NOTION_VERSION,
    "Content-Type": "application/json",
}


def request(method, url, **kwargs):
    for attempt in range(6):
        response = requests.request(method, url, headers=HEADERS, timeout=30, **kwargs)
        if response.status_code == 429:
            retry_after = float(response.headers.get("Retry-After", "1"))
            time.sleep(retry_after + 0.2)
            continue
        if response.status_code >= 500:
            time.sleep(2 ** attempt)
            continue
        response.raise_for_status()
        return response.json() if response.content else {}
    raise RuntimeError(f"Request failed after retries: {method} {url}")


def get_data_source():
    return request("GET", f"{BASE_URL}/data_sources/{DATA_SOURCE_ID}")


def get_all_pages():
    pages = []
    cursor = None

    while True:
        payload = {"page_size": 100}
        if cursor:
            payload["start_cursor"] = cursor

        result = request(
            "POST",
            f"{BASE_URL}/data_sources/{DATA_SOURCE_ID}/query",
            json=payload,
        )
        pages.extend(result.get("results", []))

        if not result.get("has_more"):
            return pages
        cursor = result.get("next_cursor")


def title_text(page, title_property):
    prop = page.get("properties", {}).get(title_property, {})
    items = prop.get("title", [])
    return "".join(item.get("plain_text", "") for item in items).strip()


def main():
    with open(MAPPING_FILE, "r", encoding="utf-8") as file:
        mapping = json.load(file)

    if not isinstance(mapping, dict) or not mapping:
        raise ValueError("Mapping JSON must be a non-empty object: country -> Travel status.")

    invalid = {
        country: status
        for country, status in mapping.items()
        if status not in STATUS_OPTIONS
    }
    if invalid:
        raise ValueError(f"Invalid Travel status values: {invalid}")

    if len(mapping) != 250:
        raise ValueError(f"Expected 250 countries in reviewed mapping, found {len(mapping)}.")

    source = get_data_source()
    properties = source.get("properties", {})
    title_properties = [
        name for name, definition in properties.items()
        if definition.get("type") == "title"
    ]
    if len(title_properties) != 1:
        raise ValueError(f"Expected exactly one title property, found: {title_properties}")
    title_property = title_properties[0]

    existing = properties.get(PROPERTY_NAME)
    if existing and existing.get("type") != "select":
        raise ValueError(
            f"'{PROPERTY_NAME}' already exists but is type "
            f"'{existing.get('type')}', expected 'select'. No changes made."
        )

    existing_options = []
    if existing:
        existing_options = [
            option.get("name")
            for option in existing.get("select", {}).get("options", [])
        ]

    pages = get_all_pages()
    pages_by_country = {}
    duplicate_page_names = []

    for page in pages:
        country = title_text(page, title_property)
        if country in pages_by_country:
            duplicate_page_names.append(country)
        pages_by_country[country] = page

    missing_in_notion = sorted(set(mapping) - set(pages_by_country))
    unexpected_in_notion = sorted(set(pages_by_country) - set(mapping))

    if duplicate_page_names:
        raise ValueError(f"Duplicate country titles in Notion: {sorted(set(duplicate_page_names))}")
    if missing_in_notion or unexpected_in_notion:
        raise ValueError(
            "Excel/Notion mismatch. "
            f"Missing in Notion: {missing_in_notion}; "
            f"not present in Excel: {unexpected_in_notion}. No changes made."
        )

    counts = Counter(mapping.values())
    print("=== MIGRATION PLAN ===")
    print(f"Notion records: {len(pages)}")
    print(f"Reviewed Excel records: {len(mapping)}")
    print(f"Target property: {PROPERTY_NAME}")
    print(f"Target options: {', '.join(STATUS_OPTIONS)}")
    for status in STATUS_OPTIONS:
        print(f"  {status}: {counts.get(status, 0)}")
    print(f"Existing '{PROPERTY_NAME}' property: {'yes' if existing else 'no'}")

    if not APPLY_CHANGES:
        print("\nDRY RUN ONLY — no Notion data was changed.")
        print("After reviewing this output, run again with APPLY_CHANGES=true to apply.")
        return

    # Create the new Select property if it does not exist.
    if not existing:
        request(
            "PATCH",
            f"{BASE_URL}/data_sources/{DATA_SOURCE_ID}",
            json={
                "properties": {
                    PROPERTY_NAME: {
                        "select": {
                            "options": [
                                {"name": "Visited", "color": "green"},
                                {"name": "Wishlist", "color": "yellow"},
                                {"name": "No plans", "color": "gray"},
                            ]
                        }
                    }
                }
            },
        )
        print(f"Created Select property '{PROPERTY_NAME}'.")
    else:
        missing_options = [name for name in STATUS_OPTIONS if name not in existing_options]
        if missing_options:
            raise ValueError(
                f"'{PROPERTY_NAME}' exists but is missing options {missing_options}. "
                "Add these options in Notion first; no page updates were made."
            )

    # Update each page. Existing fields are deliberately not modified.
    updated = 0
    for country, status in mapping.items():
        page = pages_by_country[country]
        request(
            "PATCH",
            f"{BASE_URL}/pages/{page['id']}",
            json={
                "properties": {
                    PROPERTY_NAME: {
                        "select": {"name": status}
                    }
                },
            },
        )
        updated += 1
        if updated % 25 == 0 or updated == len(mapping):
            print(f"Updated {updated}/{len(mapping)}")
        time.sleep(0.35)

    print("\nMigration complete.")
    print(f"Updated pages: {updated}")
    print("Old 'Visited' and 'Bucket list' properties were not changed.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise
