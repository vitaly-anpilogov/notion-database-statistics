"""Read-only full Books data-source export for GitHub Actions artifacts."""

import json
import os
import sys
from contextlib import redirect_stdout
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from notion_stats.client import NotionClient  # noqa: E402


EXPECTED_DATABASE_TITLE = "Reading Book Tracker"
OUTPUT_PATH = Path("Books_Notion_Full_Export.json")


def _database_title(database):
    title = database.get("title") or []
    if isinstance(title, str):
        return title.strip()
    if isinstance(title, dict):
        title = [title]
    if not isinstance(title, list):
        return ""
    return "".join(
        item.get("plain_text") or (item.get("text") or {}).get("content", "")
        for item in title
        if isinstance(item, dict)
    ).strip()


def _page_title(page):
    for prop in (page.get("properties") or {}).values():
        if prop.get("type") == "title":
            return "".join(item.get("plain_text", "") for item in prop.get("title", []))
    return ""


def build_export(client, data_source_id):
    data_source = client.get_data_source(data_source_id)
    if data_source.get("id") != data_source_id:
        raise RuntimeError("Configured ID did not resolve to the requested data source.")
    parent = data_source.get("parent") or {}
    database_id = parent.get("database_id") if parent.get("type") == "database_id" else None
    if not database_id:
        raise RuntimeError("Data source has no parent database ID.")
    database = client.get_database(database_id)
    title = _database_title(database)
    if title.strip().casefold() != EXPECTED_DATABASE_TITLE.casefold():
        raise RuntimeError(f"Unexpected parent database title: {title or '<unavailable>'}.")

    # Keep the existing client's pagination diagnostics out of Actions logs.
    with redirect_stdout(StringIO()):
        pages = client.get_all_records(data_source_id)
    if client.last_page_count < 1:
        raise RuntimeError("No complete Notion query was recorded.")
    page_ids = [page.get("id") for page in pages]
    if any(not page_id for page_id in page_ids) or len(set(page_ids)) != len(page_ids):
        raise RuntimeError("Export contains missing or duplicate Page IDs.")

    return {
        "exported_at_utc": datetime.now(timezone.utc).isoformat(),
        "data_source": {
            "id": data_source_id,
            "object": data_source.get("object"),
            "parent_database_title": title,
        },
        "record_count": len(pages),
        "query_pages": client.last_page_count,
        "pagination_complete": True,
        "schema": data_source.get("properties", {}),
        "records": [
            {
                "page_id": page.get("id"),
                "title": _page_title(page),
                "properties": page.get("properties", {}),
                "notion_payload": page,
            }
            for page in pages
        ],
    }


def run(output_path=OUTPUT_PATH, client=None, token=None, data_source_id=None):
    token = token or os.environ.get("NOTION_TOKEN")
    data_source_id = data_source_id or os.environ.get("BOOKS_DATA_SOURCE_ID")
    if not token:
        raise RuntimeError("NOTION_TOKEN is not configured.")
    if not data_source_id:
        raise RuntimeError("BOOKS_DATA_SOURCE_ID is not configured.")
    client = client or NotionClient(token)
    export = build_export(client, data_source_id)
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(export, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Full read-only export complete: {export['record_count']} records across {export['query_pages']} query pages.")
    print(f"JSON file: {output_path}")
    return export


def main():
    try:
        run()
    except Exception as exc:
        print(f"Books JSON export failed ({type(exc).__name__}); details withheld.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
