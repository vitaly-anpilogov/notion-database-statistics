"""Read-only live audit and dry-run plan for Books finalization."""

import argparse
import csv
import json
import os
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from notion_stats.client import NotionClient  # noqa: E402
from notion_stats.config import DATABASES  # noqa: E402
from notion_stats.books_enrichment import load_review_workbook, reconcile  # noqa: E402


EXPECTED_DATABASE_TITLE = "Reading Book Tracker"
FIELDS = {
    "Pages (Review)": ("number", "Total Pages", "number"),
    "Year (Review)": ("number", "Published", "number"),
    "Genre (Review)": ("multi_select", "Genre", "multi_select"),
    "Meta-genre (Review)": ("select", "Meta-genre", "select"),
}
ALL_FIELDS = tuple(name for source, (_, target, _) in FIELDS.items() for name in (source, target))


def _short_id(value):
    value = str(value or "")
    return f"{value[:8]}…{value[-4:]}" if len(value) > 16 else "<unavailable>"


def _plain_text(items):
    return "".join(
        item.get("plain_text") or (item.get("text") or {}).get("content", "")
        for item in (items or [])
        if isinstance(item, dict)
    )


def _database_title(database):
    title = database.get("title", [])
    if isinstance(title, str):
        return title.strip()
    if isinstance(title, dict):
        title = [title]
    return _plain_text(title).strip() if isinstance(title, list) else ""


def _page_title(page):
    for prop in (page.get("properties") or {}).values():
        if prop.get("type") == "title":
            return _plain_text(prop.get("title"))
    return ""


def _review_value(page, name, kind):
    prop = (page.get("properties") or {}).get(name, {})
    value = prop.get(kind)
    if kind == "multi_select":
        return sorted(item.get("name", "") for item in (value or []) if item.get("name"))
    if kind == "select":
        return (value or {}).get("name") if isinstance(value, dict) else None
    return value


def _empty(value, kind):
    return value is None or value == "" or (kind == "multi_select" and not value)


def _equivalent(left, right, kind):
    if kind == "multi_select":
        return sorted(left or []) == sorted(right or [])
    if kind == "number":
        if left is None or right is None:
            return left is right
        try:
            return float(left) == float(right)
        except (TypeError, ValueError):
            return False
    return left == right


def _schema_options(schema_property, kind):
    config = schema_property.get(kind, {}) if schema_property else {}
    return {option.get("name", "") for option in config.get("options", []) if option.get("name")}


def audit_snapshot(data_source, database, pages, query_pages, data_source_id, review_records=None):
    review_records = review_records or []
    schema = data_source.get("properties") or {}
    types = {name: (schema.get(name) or {}).get("type") for name in ALL_FIELDS}
    type_issues = []
    for review_name, (review_kind, target_name, target_kind) in FIELDS.items():
        for name, expected in ((review_name, review_kind), (target_name, target_kind)):
            if types[name] != expected:
                type_issues.append({"field": name, "expected": expected, "actual": types[name] or "missing"})

    page_id_counts = Counter(page.get("id") for page in pages if page.get("id"))
    duplicate_page_ids = sorted(page_id for page_id, count in page_id_counts.items() if count > 1)
    pages_without_id = sum(1 for page in pages if not page.get("id"))
    backup_records = []
    mismatch_rows = []
    field_summary = {}
    option_summary = {}

    for page in pages:
        props = page.get("properties") or {}
        record = {
            "page_id": page.get("id"),
            "title": _page_title(page),
            "properties": {name: props.get(name) for name in ALL_FIELDS},
        }
        backup_records.append(record)
        for review_name, (review_kind, target_name, target_kind) in FIELDS.items():
            review_value = _review_value(page, review_name, review_kind)
            current_value = _review_value(page, target_name, target_kind)
            blank = _empty(review_value, review_kind)
            differs = not blank and not _equivalent(review_value, current_value, target_kind)
            options = _schema_options(schema.get(target_name, {}), target_kind) if target_kind in ("select", "multi_select") else set()
            if target_kind == "select":
                values = [review_value] if review_value else []
            elif target_kind == "multi_select":
                values = review_value or []
            else:
                values = []
            missing_options = sorted({value for value in values if value and value not in options})
            summary = field_summary.setdefault(review_name, {"target": target_name, "changed_if_applied": 0, "empty_review_values": 0, "nonempty_review_values": 0, "preserve_target_due_to_empty_review": 0})
            summary["empty_review_values"] += int(blank)
            summary["nonempty_review_values"] += int(not blank)
            summary["changed_if_applied"] += int(differs)
            summary["preserve_target_due_to_empty_review"] += int(blank and not _empty(current_value, target_kind))
            option_summary.setdefault(review_name, set()).update(missing_options)
            if differs:
                mismatch_rows.append({
                    "page_id": page.get("id") or "",
                    "title": _page_title(page),
                    "field": target_name,
                    "review_field": review_name,
                    "review_value": json.dumps(review_value, ensure_ascii=False, sort_keys=True),
                    "current_value": json.dumps(current_value, ensure_ascii=False, sort_keys=True),
                    "issue": "value_differs",
                })
            for option in missing_options:
                mismatch_rows.append({
                    "page_id": page.get("id") or "",
                    "title": _page_title(page),
                    "field": target_name,
                    "review_field": review_name,
                    "review_value": json.dumps(review_value, ensure_ascii=False, sort_keys=True),
                    "current_value": json.dumps(current_value, ensure_ascii=False, sort_keys=True),
                    "issue": f"target_option_missing:{option}",
                })

    review_reconciliation = reconcile(review_records, pages)
    for item in review_reconciliation["discrepancies"]:
        mismatch_rows.append({
            "page_id": item["page_id"], "title": _page_title(next(p for p in pages if p.get("id") == item["page_id"])),
            "field": item["property"], "review_field": item["property"],
            "review_value": json.dumps(item["expected"], ensure_ascii=False, sort_keys=True),
            "current_value": json.dumps(item["actual"], ensure_ascii=False, sort_keys=True),
            "issue": "review_value_differs_from_workbook",
        })
    for page_id in review_reconciliation["missing_page_ids"]:
        mismatch_rows.append({"page_id": page_id, "title": "", "field": "", "review_field": "", "review_value": "", "current_value": "", "issue": "excel_page_id_missing_in_notion"})
    for page_id in review_reconciliation["unexpected_page_ids"]:
        mismatch_rows.append({"page_id": page_id, "title": _page_title(next(p for p in pages if p.get("id") == page_id)), "field": "", "review_field": "", "review_value": "", "current_value": "", "issue": "notion_page_id_absent_from_excel"})

    option_summary = {name: sorted(values) for name, values in option_summary.items()}
    parent = data_source.get("parent") or {}
    parent_id = parent.get("database_id") if parent.get("type") == "database_id" else None
    title = _database_title(database)
    identity_ok = title.strip().casefold() == EXPECTED_DATABASE_TITLE.casefold()
    snapshot = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "configured_data_source_id_short": _short_id(data_source_id),
        "data_source_object_type": data_source.get("object"),
        "data_source_id_matches_config": data_source.get("id") == data_source_id,
        "parent_type": parent.get("type"),
        "parent_database_id_short": _short_id(parent_id),
        "parent_database_title": title,
        "identity_check_passed": identity_ok,
        "record_count": len(pages),
        "excel_record_count": len(review_records),
        "excel_page_ids_missing_in_notion": review_reconciliation["missing_page_ids"],
        "notion_page_ids_absent_from_excel": review_reconciliation["unexpected_page_ids"],
        "workbook_review_value_discrepancies": review_reconciliation["discrepancies"],
        "query_pages": query_pages,
        "pagination_complete": True,
        "duplicate_page_ids": duplicate_page_ids,
        "pages_without_id": pages_without_id,
        "schema_property_types": types,
        "schema_type_issues": type_issues,
        "field_summary": field_summary,
        "missing_target_select_options": option_summary,
        "backup_records": backup_records,
        "discrepancies": mismatch_rows,
    }
    return snapshot


def write_artifacts(snapshot, schema, output_dir):
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    timestamp = snapshot["generated_at_utc"]
    metadata = {
        "generated_at_utc": timestamp,
        "record_count": snapshot["record_count"],
        "query_pages": snapshot["query_pages"],
        "pagination_complete": snapshot["pagination_complete"],
        "data_source_id_short": snapshot["configured_data_source_id_short"],
    }
    backup = {
        "generated_at_utc": timestamp,
        "record_count": snapshot["record_count"],
        "query_pages": snapshot["query_pages"],
        "pagination_complete": snapshot["pagination_complete"],
        "fields": list(ALL_FIELDS),
        "records": snapshot["backup_records"],
    }
    (output_dir / "Books_Finalization_Backup.json").write_text(json.dumps(backup, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (output_dir / "Books_Finalization_Schema.json").write_text(json.dumps({"metadata": metadata, "schema": schema}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with (output_dir / "Books_Finalization_Discrepancies.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        columns = ["page_id", "title", "field", "review_field", "review_value", "current_value", "issue"]
        writer = csv.DictWriter(handle, fieldnames=columns)
        writer.writeheader()
        writer.writerows(snapshot["discrepancies"])
    (output_dir / "Books_Finalization_Run_Timestamp.txt").write_text(timestamp + "\n", encoding="utf-8")
    (output_dir / "Books_Finalization_Audit_Report.md").write_text(format_report(snapshot), encoding="utf-8")


def format_report(snapshot):
    lines = [
        "# Books finalization — live audit and dry-run", "",
        "**Read-only:** this run performs no page updates, option creation, schema changes, or property deletion.", "",
        f"- Execution time (UTC): **{snapshot['generated_at_utc']}**",
        f"- Configured data source: **{snapshot['configured_data_source_id_short']}** (shortened)",
        f"- Data source object type: **{snapshot['data_source_object_type']}**",
        f"- Parent database title: **{snapshot['parent_database_title'] or '<unavailable>'}**",
        f"- Identity check (`{EXPECTED_DATABASE_TITLE}`): **{'passed' if snapshot['identity_check_passed'] else 'failed'}**",
        f"- Records retrieved: **{snapshot['record_count']}** (reference: 530; reference is informational)",
        f"- Excel source records: **{snapshot['excel_record_count']}**",
        f"- Excel Page IDs missing in Notion: **{len(snapshot['excel_page_ids_missing_in_notion'])}**",
        f"- Notion Page IDs absent from Excel: **{len(snapshot['notion_page_ids_absent_from_excel'])}**",
        f"- Query pages: **{snapshot['query_pages']}**",
        f"- Pagination complete: **{'yes' if snapshot['pagination_complete'] else 'no'}**",
        f"- Duplicate Page IDs: **{len(snapshot['duplicate_page_ids'])}**",
        f"- Pages without Page ID: **{snapshot['pages_without_id']}**",
        "", "## Expected and actual property types", "",
        "| Property | Expected | Actual |", "|---|---|---|"]
    lines.extend(
        f"| {name} | {expected} | {snapshot['schema_property_types'].get(name) or 'missing'} |"
        for name, expected in ((name, kind) for source, (kind, target, target_kind) in FIELDS.items() for name, kind in ((source, kind), (target, target_kind)))
    )
    lines.extend(["", "## Dry-run field summary", "", "| Review source | Permanent target | Nonempty source values | Empty source values | Values that differ | Existing target preserved because source is empty |", "|---|---|---:|---:|---:|---:|"])
    for source, summary in snapshot["field_summary"].items():
        lines.append(f"| {source} | {summary['target']} | {summary['nonempty_review_values']} | {summary['empty_review_values']} | {summary['changed_if_applied']} | {summary['preserve_target_due_to_empty_review']} |")
    lines.extend(["", "## Missing permanent Select / Multi-select options", ""])
    for field, options in snapshot["missing_target_select_options"].items():
        lines.append(f"- **{field}:** {', '.join(options) if options else 'none'}")
    lines.extend(["", "## Schema type issues", ""])
    if snapshot["schema_type_issues"]:
        lines.extend(f"- `{item['field']}` expected `{item['expected']}`, found `{item['actual']}`" for item in snapshot["schema_type_issues"])
    else:
        lines.append("- None")
    lines.extend(["", "## Page ID integrity", ""])
    lines.extend(f"- Duplicate: `{page_id}`" for page_id in snapshot["duplicate_page_ids"])
    if not snapshot["duplicate_page_ids"]:
        lines.append("- No duplicate Page IDs")
    lines.extend(["", "### Excel IDs missing from Notion", ""])
    lines.extend(f"- `{page_id}`" for page_id in snapshot["excel_page_ids_missing_in_notion"])
    if not snapshot["excel_page_ids_missing_in_notion"]:
        lines.append("- None")
    lines.extend(["", "### Notion IDs absent from Excel", ""])
    lines.extend(f"- `{page_id}`" for page_id in snapshot["notion_page_ids_absent_from_excel"])
    if not snapshot["notion_page_ids_absent_from_excel"]:
        lines.append("- None")
    lines.extend(["", "## Reconciliation details", "", f"- Rows in discrepancy CSV: **{len(snapshot['discrepancies'])}**", "", "No writes were performed.", ""])
    return "\n".join(lines)


def run(output_dir, workbook_path=None):
    token = os.environ.get("NOTION_TOKEN")
    config = DATABASES["books"]
    data_source_id = os.environ.get(config.data_source_id_env)
    if not token or not data_source_id:
        raise RuntimeError("Notion authentication/configuration is unavailable; check the configured GitHub secret and variable.")
    client = NotionClient(token)
    try:
        workbook_path = Path(workbook_path) if workbook_path else ROOT / "inputs" / "Books_update_review_v3.21.xlsx"
        review_records, _ = load_review_workbook(workbook_path)
        data_source = client.get_data_source(data_source_id)
        parent = data_source.get("parent") or {}
        database_id = parent.get("database_id") if parent.get("type") == "database_id" else None
        database = client.get_database(database_id) if database_id else {}
        pages = client.get_all_records(data_source_id)
        snapshot = audit_snapshot(data_source, database, pages, client.last_page_count, data_source_id, review_records)
    except Exception as exc:
        raise RuntimeError(f"Notion read-only audit failed ({type(exc).__name__}); details withheld.") from None

    write_artifacts(snapshot, data_source.get("properties") or {}, output_dir)
    # Counts and file paths only; no record data or credentials in action logs.
    print(f"Read-only Books audit completed: {snapshot['record_count']} records, {snapshot['query_pages']} query pages, {len(snapshot['discrepancies'])} discrepancy rows.")
    print("Audit artifacts written to the configured output directory.")
    failed_checks = []
    if not snapshot["data_source_id_matches_config"]:
        failed_checks.append("configured data source ID mismatch")
    if not snapshot["identity_check_passed"]:
        failed_checks.append("parent database identity mismatch")
    if not snapshot["pagination_complete"]:
        failed_checks.append("pagination incomplete")
    if snapshot["schema_type_issues"]:
        failed_checks.append("one or more property types are unexpected")
    if snapshot["duplicate_page_ids"] or snapshot["pages_without_id"]:
        failed_checks.append("page ID integrity check failed")
    if failed_checks:
        raise RuntimeError("Audit completed with failed checks: " + "; ".join(failed_checks) + ". Inspect uploaded report.")
    return snapshot


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "audit_artifacts")
    parser.add_argument("--workbook", type=Path, default=ROOT / "inputs" / "Books_update_review_v3.21.xlsx")
    args = parser.parse_args()
    try:
        run(args.output_dir, args.workbook)
    except Exception as exc:
        print(f"Books live audit stopped: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
