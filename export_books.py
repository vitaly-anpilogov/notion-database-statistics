"""Local-only read-only export of every page in the configured Books data source."""

import csv
import io
import json
import os
import sys
from collections import Counter
from contextlib import redirect_stdout
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from notion_stats.client import NotionClient  # noqa: E402


OUTPUT_DIR = PROJECT_ROOT / "work" / "books-enrichment"
JSON_PATH = OUTPUT_DIR / "books-export.json"
CSV_PATH = OUTPUT_DIR / "books-export.csv"
REPORT_PATH = OUTPUT_DIR / "export-report.md"
REQUIRED_FIELDS = (
    "Author",
    "ISBN",
    "Published",
    "Total Pages",
    "Current Page",
    "Progress %",
    "Status",
)
COMPLETED_STATUS = "Completed"


def scalar_value(value):
    """Convert a Notion property value to a readable CSV/report value."""
    if value is None:
        return ""
    if isinstance(value, (str, int, float, bool)):
        return str(value)
    if isinstance(value, list):
        return "; ".join(filter(None, (scalar_value(item) for item in value)))
    if isinstance(value, dict):
        if "plain_text" in value:
            return str(value.get("plain_text") or "")
        if "name" in value:
            return str(value.get("name") or "")
        if "start" in value:
            end = value.get("end")
            return f"{value['start']}/{end}" if end else str(value["start"])
        if "url" in value:
            return str(value.get("url") or "")
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


def property_value(prop):
    """Read common Notion property types while retaining raw data elsewhere."""
    if not isinstance(prop, dict):
        return ""
    prop_type = prop.get("type")
    value = prop.get(prop_type) if prop_type else None
    if prop_type in ("title", "rich_text"):
        return "".join(item.get("plain_text", "") for item in value or [])
    if prop_type in ("select", "status"):
        return (value or {}).get("name", "")
    if prop_type == "multi_select":
        return "; ".join(item.get("name", "") for item in value or [])
    if prop_type == "formula" and isinstance(value, dict):
        formula_type = value.get("type")
        return scalar_value(value.get(formula_type)) if formula_type else ""
    return scalar_value(value)


def is_filled(value):
    if value is None or value == "":
        return False
    if isinstance(value, (list, dict)):
        return bool(value)
    return True


def title_for(properties):
    for name, prop in properties.items():
        if prop.get("type") == "title":
            return property_value(prop)
    return ""


def status_for(properties):
    prop = properties.get("Status", {})
    value = (prop.get(prop.get("type"), {}) or {}) if prop else {}
    return value.get("name", "") if isinstance(value, dict) else ""


def get_number(properties, name):
    prop = properties.get(name, {})
    prop_type = prop.get("type")
    value = prop.get(prop_type) if prop_type else None
    if prop_type == "formula" and isinstance(value, dict):
        value = value.get(value.get("type"))
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def markdown_table(headers, rows):
    def cell(value):
        return str(value).replace("|", "\\|").replace("\n", " ")

    lines = ["| " + " | ".join(headers) + " |", "| " + " | ".join("---" for _ in headers) + " |"]
    lines.extend("| " + " | ".join(cell(value) for value in row) + " |" for row in rows)
    return "\n".join(lines)


def make_report(records, page_count):
    total = len(records)
    page_ids = [record.get("id", "") for record in records]
    id_counts = Counter(page_ids)
    duplicate_ids = {page_id for page_id, count in id_counts.items() if page_id and count > 1}
    duplicate_rows = sum(id_counts[page_id] for page_id in duplicate_ids)
    properties_by_record = [record.get("properties", {}) for record in records]

    property_names = sorted({name for props in properties_by_record for name in props})
    fill_rows = []
    for name in property_names:
        filled = sum(is_filled(property_value(props.get(name, {}))) for props in properties_by_record)
        fill_rows.append((name, filled, total - filled, f"{filled / total:.1%}" if total else "0.0%"))

    missing_titles = sum(not title_for(props).strip() for props in properties_by_record)
    status_counts = Counter(status_for(props) or "(empty)" for props in properties_by_record)
    no_total_pages = 0
    completed_behind = 0
    for props in properties_by_record:
        total_pages = get_number(props, "Total Pages")
        current_page = get_number(props, "Current Page")
        if total_pages is None or total_pages == 0:
            no_total_pages += 1
        if status_for(props) == COMPLETED_STATUS and total_pages is not None and current_page is not None and current_page < total_pages:
            completed_behind += 1

    incomplete_fields = sum(total - row[1] for row in fill_rows if row[0] in REQUIRED_FIELDS)
    incomplete_rows = sum(
        any(not is_filled(property_value(props.get(name, {}))) for name in REQUIRED_FIELDS)
        for props in properties_by_record
    )
    status_rows = [(name, count) for name, count in sorted(status_counts.items())]
    filled_rows = [(name, filled, missing, percent) for name, filled, missing, percent in fill_rows if name in REQUIRED_FIELDS]

    return "\n".join([
        "# Books export report",
        "",
        "## Export integrity",
        "",
        f"- Records exported: **{total}**",
        f"- Successful Notion query pages: **{page_count}**",
        f"- Pagination: **complete** (the existing client followed every cursor; missing or repeated cursors cause export failure)",
        f"- Duplicate Page IDs: **{len(duplicate_ids)} IDs**, affecting **{duplicate_rows} records**",
        f"- Books without a title: **{missing_titles}**",
        f"- Records missing at least one of the checked fields: **{incomplete_rows}** ({incomplete_fields} field-level gaps across checked fields)",
        "",
        "## Checked field completeness",
        "",
        markdown_table(("Property", "Filled", "Missing", "Filled %"), filled_rows),
        "",
        "## Status distribution",
        "",
        markdown_table(("Status", "Books"), status_rows),
        "",
        f"- Completed books: **{status_counts.get(COMPLETED_STATUS, 0)}**",
        f"- Books with missing or zero Total Pages: **{no_total_pages}**",
        f"- Completed books with Current Page below Total Pages: **{completed_behind}**",
        "",
        "The JSON export includes every original Notion page payload and all original properties. The CSV includes a readable column for every property plus the full page payload.",
        "",
    ])


def run_export():
    if os.environ.get("GITHUB_ACTIONS", "").casefold() == "true":
        raise RuntimeError("The full Books export is local-only and cannot run in GitHub Actions.")

    token = os.environ.get("NOTION_TOKEN")
    data_source_id = os.environ.get("BOOKS_DATA_SOURCE_ID")
    if not token or not data_source_id:
        raise RuntimeError("Required local environment variables are unavailable.")

    client = NotionClient(token)
    # The existing client logs the data source ID; suppress its stdout for this export.
    try:
        with redirect_stdout(io.StringIO()):
            records = client.get_all_records(data_source_id)
    except Exception:
        raise RuntimeError("Notion export failed. Check the workflow configuration and Notion access.") from None

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    export = {
        "data_source": "Books",
        "record_count": len(records),
        "query_pages": client.last_page_count,
        "pagination_complete": True,
        "records": [
            {
                "page_id": record.get("id"),
                "title": title_for(record.get("properties", {})),
                "properties": record.get("properties", {}),
                "notion_payload": record,
            }
            for record in records
        ],
    }
    JSON_PATH.write_text(json.dumps(export, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    property_names = sorted({name for record in records for name in record.get("properties", {})})
    reserved_columns = {"Page ID", "Title", "Notion Payload"}
    property_columns = {
        name: (f"Property: {name}" if name in reserved_columns else name)
        for name in property_names
    }
    columns = ["Page ID", "Title", *property_columns.values(), "Notion Payload"]
    with CSV_PATH.open("w", encoding="utf-8-sig", newline="") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        for record in records:
            properties = record.get("properties", {})
            row = {
                "Page ID": record.get("id", ""),
                "Title": title_for(properties),
                "Notion Payload": json.dumps(record, ensure_ascii=False, separators=(",", ":")),
            }
            row.update({
                property_columns[name]: property_value(properties.get(name, {}))
                for name in property_names
            })
            writer.writerow(row)

    REPORT_PATH.write_text(make_report(records, client.last_page_count), encoding="utf-8")
    print(f"Export complete: {len(records)} records across {client.last_page_count} query pages.")
    print("Files written to work/books-enrichment/.")


if __name__ == "__main__":
    try:
        run_export()
    except RuntimeError as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1) from None
