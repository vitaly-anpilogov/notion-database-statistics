"""Dry-run-first, Page-ID-keyed update and full export for the Books data source."""

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from notion_stats.books_enrichment import (  # noqa: E402
    REVIEW_FIELDS,
    export_records,
    format_id_reconciliation_report,
    id_reconciliation,
    load_id_reconciliation_workbook,
    load_review_workbook,
    page_update_payload,
    reconcile,
    schema_additions,
)
from notion_stats.client import NotionClient  # noqa: E402


ROOT = Path(__file__).resolve().parent
DEFAULT_WORKBOOK = Path("/Users/vitalii/Downloads/Books_update_review_v3.21.xlsx")
EXPECTED_BOOKS_DATABASE_TITLE = "Reading Book Tracker"


def _title(obj):
    """Extract the database title from Notion's rich-text title field."""
    title = obj.get("title", [])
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


def _short_id(value):
    value = str(value or "")
    return f"{value[:8]}…{value[-4:]}" if len(value) > 16 else (value or "<missing>")


def _database_parent_identity(client, data_source, configured_data_source_id):
    """Retrieve and validate the parent database without trusting DS labels."""
    parent = data_source.get("parent") or {}
    parent_type = parent.get("type", "<missing>")
    parent_id = parent.get("database_id") if parent_type == "database_id" else parent.get(parent_type)
    print(f"Configured data source ID: {_short_id(configured_data_source_id)}")
    print(f"Data source object type: {data_source.get('object', '<missing>')}")
    print(f"Parent object type: {parent_type}")
    print(f"Parent object ID: {_short_id(parent_id)}")

    database_title = ""
    if parent_type == "database_id" and parent_id:
        database = client.get_database(parent_id)
        database_title = _title(database)
    print(f"Parent database title: {database_title or '<unavailable>'}")
    passed = database_title.strip().casefold() == EXPECTED_BOOKS_DATABASE_TITLE.casefold()
    print(f"Books identity check: {'passed' if passed else 'failed'}")
    return database_title, passed


def _page_ids(records):
    ids = [page.get("id") for page in records]
    if None in ids or len(ids) != len(set(ids)):
        raise RuntimeError("Notion returned missing or duplicate page IDs; no changes were made.")
    return ids


def _report(*, mode, source_count, before_count, updated, skipped, failed, reconciliation, pages):
    discrepancies = reconciliation.get("discrepancies", [])
    lines = [
        "# Books Notion Update Report", "",
        f"- Run mode: **{mode}**",
        f"- Generated (UTC): **{datetime.now(timezone.utc).isoformat()}**",
        f"- Excel source records: **{source_count}**",
        f"- Notion records retrieved before update: **{before_count}**",
        f"- Successfully updated: **{updated}**",
        f"- Skipped: **{skipped}**",
        f"- Failed update operations: **{failed}**",
        f"- Page IDs missing in Notion: **{len(reconciliation.get('missing_page_ids', []))}**",
        f"- Page IDs unexpected in Notion (not in source): **{len(reconciliation.get('unexpected_page_ids', []))}**",
        f"- Read-back discrepancies: **{len(discrepancies)}**",
        f"- Pagination complete: **{'yes' if pages else 'not run'}**",
        "",
        "## Missing Page IDs", "",
        *([f"- `{page_id}`" for page_id in reconciliation.get("missing_page_ids", [])] or ["- None"]),
        "", "## Unexpected Page IDs", "",
        *([f"- `{page_id}`" for page_id in reconciliation.get("unexpected_page_ids", [])] or ["- None"]),
        "", "## Value discrepancies", "",
    ]
    if discrepancies:
        lines += ["| Page ID | Property | Expected | Actual |", "|---|---|---|---|"]
        lines += [
            f"| `{item['page_id']}` | {item['property']} | {json.dumps(item['expected'], ensure_ascii=False)} | {json.dumps(item['actual'], ensure_ascii=False)} |"
            for item in discrepancies
        ]
    else:
        lines.append("- None")
    lines += ["", "## Export", "", f"- Records in final export: **{len(pages)}**", "- Export pagination: **complete**" if pages else "- Export not created", ""]
    return "\n".join(lines)


def run_id_reconciliation(client, data_source_id, workbook_path, report_path):
    """Strictly read-only comparison; this mode intentionally reports identity mismatch."""
    workbook_rows = load_id_reconciliation_workbook(workbook_path)
    data_source = client.get_data_source(data_source_id)
    if data_source.get("id") != data_source_id:
        raise RuntimeError("Configured ID did not resolve to the requested Notion data source.")
    parent = data_source.get("parent") or {}
    parent_type = parent.get("type", "<missing>")
    parent_id = parent.get("database_id") if parent_type == "database_id" else parent.get(parent_type)
    database_title, _identity_passed = _database_parent_identity(client, data_source, data_source_id)
    records = client.get_all_records(data_source_id)
    result = id_reconciliation(workbook_rows, records)
    report = format_id_reconciliation_report(
        result,
        data_source_id=_short_id(data_source_id),
        data_source_type=data_source.get("object", "<missing>"),
        parent_type=parent_type,
        parent_id=_short_id(parent_id),
        database_title=database_title,
        query_pages=client.last_page_count,
    )
    report_path = Path(report_path)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(report, encoding="utf-8")
    print(f"Read-only Page ID reconciliation: {result['matched_page_ids']} shared; {len(result['missing_page_ids'])} Excel IDs missing; {len(result['extra_page_ids'])} Notion-only IDs.")
    print(f"Title/author discrepancies: {len(result['title_author_discrepancies'])}.")
    print(f"Reconciliation report saved: {report_path}")
    return result


def run(args):
    token = os.environ.get("NOTION_TOKEN")
    data_source_id = os.environ.get("BOOKS_DATA_SOURCE_ID")
    if not token or not data_source_id:
        raise RuntimeError("NOTION_TOKEN and BOOKS_DATA_SOURCE_ID must be configured in the project environment.")
    if args.apply and not args.permissions_confirmed:
        raise RuntimeError("Apply requires --permissions-confirmed after verifying Notion page-update and schema-update grants.")

    review, dictionaries = load_review_workbook(args.workbook)
    if len(review) != 530:
        raise RuntimeError(f"Expected 530 source records; found {len(review)}. No changes were made.")
    print("Validated 530 workbook rows, unique Page IDs, all four values, and workbook dictionaries.")

    client = NotionClient(token)
    if getattr(args, "reconcile_only", False):
        run_id_reconciliation(
            client,
            data_source_id,
            args.workbook,
            getattr(args, "reconciliation_report", ROOT / "Books_Notion_ID_Reconciliation.md"),
        )
        return 0

    data_source = client.get_data_source(data_source_id)
    if data_source.get("id") != data_source_id:
        raise RuntimeError("Configured ID did not resolve to the requested Notion data source.")
    database_title, identity_passed = _database_parent_identity(client, data_source, data_source_id)
    if not identity_passed:
        actual = database_title if database_title else "<unavailable>"
        raise RuntimeError(f"Configured data source parent database is {actual!r}, not {EXPECTED_BOOKS_DATABASE_TITLE!r}; no changes were made.")

    schema = data_source.get("properties", {})
    additions = schema_additions(schema, review)
    records = client.get_all_records(data_source_id)
    notion_ids = _page_ids(records)
    reconciliation = reconcile(review, records)
    matched = len(review) - len(reconciliation["missing_page_ids"])
    print(f"Retrieved {len(records)} Notion records across {client.last_page_count} pages; {matched}/530 source IDs matched.")
    if reconciliation["unexpected_page_ids"]:
        print(f"Notion-only Page IDs ({len(reconciliation['unexpected_page_ids'])}): " + ", ".join(reconciliation["unexpected_page_ids"]))
    if reconciliation["missing_page_ids"]:
        print("Missing source Page IDs: " + ", ".join(reconciliation["missing_page_ids"]))
        raise RuntimeError("Not all source IDs exist in Books; no changes were made.")
    if len(notion_ids) < 530:
        raise RuntimeError("Books data source contains fewer than 530 pages; no changes were made.")

    if not args.apply:
        print(f"DRY RUN: would add/update schema for {len(additions)} properties and update 530 matched pages.")
        return 0

    updated = 0
    failures = []
    try:
        if additions:
            client.update_data_source(data_source_id, additions)
            print(f"Updated schema for {len(additions)} properties.")
        for index, row in enumerate(review, start=1):
            client.update_page_properties(row["page_id"], page_update_payload(row))
            updated += 1
            if index % 50 == 0 or index == len(review):
                print(f"Update progress: {index}/530")
    except Exception as error:
        failures.append(f"{type(error).__name__}: update operation failed; details withheld")

    # The complete read-back is the verification source, never PATCH responses.
    readback = client.get_all_records(data_source_id)
    final_reconciliation = reconcile(review, readback)
    exact = 530 - len(final_reconciliation["missing_page_ids"])
    final_schema = client.get_data_source(data_source_id).get("properties", {})
    invalid_options = []
    for prop_name, (kind, _) in REVIEW_FIELDS.items():
        prop = final_schema.get(prop_name, {})
        if prop.get("type") != kind:
            invalid_options.append(f"{prop_name}: expected {kind}, found {prop.get('type', 'missing')}")
        elif kind in ("select", "multi_select"):
            available = {item.get("name") for item in prop.get(kind, {}).get("options", [])}
            expected = {g for item in review for g in (item[prop_name] if isinstance(item[prop_name], list) else [item[prop_name]])}
            invalid_options.extend(f"{prop_name}: missing option {value}" for value in sorted(expected - available))
    failed_count = min(len(failures), 1)
    skipped_count = max(0, len(review) - updated - failed_count)
    final_report = _report(
        mode="apply", source_count=len(review), before_count=len(records), updated=updated,
        skipped=skipped_count, failed=failed_count, reconciliation=final_reconciliation,
        pages=readback,
    )
    final_report += "\n## Invalid or missing Notion options\n\n" + ("\n".join(f"- {x}" for x in invalid_options) if invalid_options else "- None") + "\n"
    paths = export_records(readback, args.output_dir, final_report, final_schema)
    print(f"Read-back reconciliation: {exact}/530 matched; {len(final_reconciliation['discrepancies'])} value discrepancies.")
    print("Exported complete paginated Books database:")
    for path in paths:
        print(path)
    if failures or final_reconciliation["discrepancies"] or final_reconciliation["missing_page_ids"] or invalid_options:
        raise RuntimeError("Update did not pass independent reconciliation; see Books_Notion_Update_Report.md.")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workbook", type=Path, default=DEFAULT_WORKBOOK)
    parser.add_argument("--output-dir", type=Path, default=ROOT)
    run_mode = parser.add_mutually_exclusive_group()
    run_mode.add_argument("--apply", action="store_true", help="Apply changes; dry-run is the default.")
    run_mode.add_argument("--reconcile-only", action="store_true", help="Read all source pages and compare IDs, titles, and authors without writes or the normal title gate.")
    parser.add_argument("--reconciliation-report", type=Path, default=ROOT / "Books_Notion_ID_Reconciliation.md")
    parser.add_argument("--permissions-confirmed", action="store_true", help="Confirm the Notion connection has update content and schema-update access.")
    args = parser.parse_args()
    try:
        return run(args)
    except Exception as error:
        print(f"Books update stopped: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
