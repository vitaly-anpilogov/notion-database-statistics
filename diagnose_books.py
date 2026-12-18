"""Read-only Books diagnostics that logs aggregate counts only."""

import os
import sys
from collections import Counter

import requests


BASE = "https://api.notion.com/v1"
NOTION_VERSION = "2025-09-03"
PROPERTY_TYPES = (
    "title", "rich_text", "number", "select", "multi_select", "status", "date",
    "checkbox", "url", "email", "phone_number", "formula", "relation", "rollup",
    "people", "files", "created_time", "created_by", "last_edited_time",
    "last_edited_by", "unique_id", "verification", "button", "place", "unknown",
)


def get_headers(token):
    return {
        "Authorization": f"Bearer {token}",
        "Notion-Version": NOTION_VERSION,
        "Content-Type": "application/json",
    }


def get_all_pages(data_source_id, headers):
    pages = []
    payload = {"page_size": 100}
    seen_cursors = set()

    while True:
        response = requests.post(
            f"{BASE}/data_sources/{data_source_id}/query",
            headers=headers,
            json=payload,
            timeout=30,
        )
        response.raise_for_status()
        result = response.json()
        pages.extend(result.get("results", []))

        if not result.get("has_more"):
            return pages

        cursor = result.get("next_cursor")
        if not cursor or cursor in seen_cursors:
            raise RuntimeError("Notion pagination returned an invalid cursor.")
        seen_cursors.add(cursor)
        payload["start_cursor"] = cursor


def main():
    token = os.environ.get("NOTION_TOKEN")
    data_source_id = os.environ.get("BOOKS_DATA_SOURCE_ID")
    if not token or not data_source_id:
        print("Books diagnosis requires configured access.", file=sys.stderr)
        return 1

    headers = get_headers(token)
    try:
        schema_response = requests.get(
            f"{BASE}/data_sources/{data_source_id}",
            headers=headers,
            timeout=30,
        )
        schema_response.raise_for_status()
        schema = schema_response.json()
        pages = get_all_pages(data_source_id, headers)
    except Exception:
        # Do not log request exceptions, response bodies, URLs, or page data.
        print("Books diagnosis failed. Check workflow configuration and Notion access.", file=sys.stderr)
        return 1

    property_type_counts = Counter()
    for prop in schema.get("properties", {}).values():
        prop_type = prop.get("type", "unknown")
        property_type_counts[prop_type if prop_type in PROPERTY_TYPES else "other"] += 1
    print("=== BOOKS DATABASE DIAGNOSTICS (AGGREGATE ONLY) ===")
    print(f"Total records: {len(pages)}")
    print(f"Total properties: {sum(property_type_counts.values())}")
    print("Property counts by type:")
    for prop_type, count in sorted(property_type_counts.items()):
        print(f"  {prop_type}: {count}")
    print("Record values, property names, IDs, and URLs are not logged.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
