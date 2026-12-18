"""Set Current Page to Total Pages for every Completed Books record."""

import argparse
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from notion_stats.client import NotionClient  # noqa: E402


EXPECTED_DATABASE_TITLE = "Reading Book Tracker"
OUTPUT_PATH = Path("Completed_Books_Current_Page_Update.log")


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


def _title(page):
    for prop in (page.get("properties") or {}).values():
        if prop.get("type") == "title":
            return "".join(item.get("plain_text", "") for item in prop.get("title", []))
    return ""


def _status(page, status_type):
    prop = (page.get("properties") or {}).get("Status") or {}
    value = prop.get(status_type)
    return value.get("name") if isinstance(value, dict) else None


def _number(page, property_name):
    prop = (page.get("properties") or {}).get(property_name) or {}
    value = prop.get("number")
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _display(value):
    if value is None:
        return "<empty>"
    return str(int(value)) if value.is_integer() else str(value)


def _write_log(path, lines):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")


def run(mode="dry-run", output_path=OUTPUT_PATH, client=None, token=None, data_source_id=None):
    if mode not in ("dry-run", "apply"):
        raise ValueError("Mode must be dry-run or apply.")
    started = datetime.now(timezone.utc).isoformat()
    lines = [
        "Completed Books: Current Page → Total Pages",
        f"Started (UTC): {started}",
        f"Mode: {mode}",
        "",
    ]
    updated = []
    already_correct = []
    failures = []
    completed_count = 0
    verification_errors = []
    try:
        token = token or os.environ.get("NOTION_TOKEN")
        data_source_id = data_source_id or os.environ.get("BOOKS_DATA_SOURCE_ID")
        if not token:
            raise RuntimeError("NOTION_TOKEN is not configured.")
        if not data_source_id:
            raise RuntimeError("BOOKS_DATA_SOURCE_ID is not configured.")
        client = client or NotionClient(token)

        data_source = client.get_data_source(data_source_id)
        if data_source.get("id") != data_source_id:
            raise RuntimeError("Configured ID did not resolve to the requested data source.")
        parent = data_source.get("parent") or {}
        database_id = parent.get("database_id") if parent.get("type") == "database_id" else None
        if not database_id:
            raise RuntimeError("Data source has no parent database ID.")
        database = client.get_database(database_id)
        title = _database_title(database)
        if title.casefold() != EXPECTED_DATABASE_TITLE.casefold():
            raise RuntimeError(f"Unexpected parent database title: {title or '<unavailable>'}.")

        schema = data_source.get("properties") or {}
        status_type = (schema.get("Status") or {}).get("type")
        if status_type not in ("status", "select"):
            raise RuntimeError(f"Status has unexpected type: {status_type or 'missing'}.")
        for name in ("Current Page", "Total Pages"):
            kind = (schema.get(name) or {}).get("type")
            if kind != "number":
                raise RuntimeError(f"{name} has unexpected type: {kind or 'missing'}.")

        pages = client.get_all_records(data_source_id)
        page_ids = [page.get("id") for page in pages]
        if any(not page_id for page_id in page_ids) or len(set(page_ids)) != len(page_ids):
            raise RuntimeError("Retrieved records contain missing or duplicate Page IDs.")
        completed = [page for page in pages if _status(page, status_type) == "Completed"]
        completed_count = len(completed)
        invalid_totals = [page for page in completed if _number(page, "Total Pages") is None]
        if invalid_totals:
            for page in invalid_totals:
                failures.append((page.get("id", "<missing>"), "Total Pages is empty or not numeric"))
            raise RuntimeError(f"{len(invalid_totals)} Completed records have no numeric Total Pages; no pages were updated.")

        lines.extend([
            f"Database: {title}",
            f"Records retrieved: {len(pages)} across {client.last_page_count} query pages",
            f"Completed records found: {completed_count}",
            "",
        ])
        if mode == "apply":
            for page in completed:
                page_id = page["id"]
                page_title = _title(page) or "<untitled>"
                current = _number(page, "Current Page")
                total = _number(page, "Total Pages")
                if current is not None and current == total:
                    already_correct.append((page_id, page_title, total))
                    continue
                try:
                    client.update_page_properties(page_id, {"Current Page": {"number": total}})
                    updated.append((page_id, page_title, current, total))
                except Exception as exc:
                    failures.append((page_id, f"update request failed ({type(exc).__name__})"))

            try:
                readback = client.get_all_records(data_source_id)
            except Exception as exc:
                raise RuntimeError(f"Read-back query failed ({type(exc).__name__}).") from None
            readback_by_id = {page.get("id"): page for page in readback}
            if len(readback) != len(pages) or len(readback_by_id) != len(readback):
                verification_errors.append(("<database>", f"record set changed: expected {len(pages)}, got {len(readback)}"))
            for page in completed:
                page_id = page["id"]
                current_page = readback_by_id.get(page_id)
                if current_page is None:
                    verification_errors.append((page_id, "page missing from read-back"))
                    continue
                actual_status = _status(current_page, status_type)
                expected_total = _number(current_page, "Total Pages")
                actual_current = _number(current_page, "Current Page")
                if actual_status == "Completed" and (
                    expected_total is None or actual_current != expected_total
                ):
                    verification_errors.append((
                        page_id,
                        f"verification mismatch: Current Page={_display(actual_current)}, Total Pages={_display(expected_total)}",
                    ))
        else:
            for page in completed:
                page_id = page["id"]
                page_title = _title(page) or "<untitled>"
                current = _number(page, "Current Page")
                total = _number(page, "Total Pages")
                if current is not None and current == total:
                    already_correct.append((page_id, page_title, total))
                else:
                    updated.append((page_id, page_title, current, total))

    except Exception as exc:
        lines.extend([f"Run error: {exc}", ""])

    lines.extend(["Updated records" if mode == "apply" else "Records that would be updated", "----------------"])
    if updated:
        for page_id, title, old, total in updated:
            lines.append(f"{page_id} | {title} | Current Page: {_display(old)} → {_display(total)}")
    else:
        lines.append("None")
    lines.extend(["", "Already correct", "----------------"])
    lines.extend(
        [f"{page_id} | {title} | Current Page: {_display(total)}" for page_id, title, total in already_correct]
        or ["None"]
    )
    lines.extend(["", "Failures", "--------"])
    lines.extend([f"{page_id} | {detail}" for page_id, detail in failures] or ["None"])
    lines.extend(["", "Verification errors", "-------------------"])
    lines.extend([f"{page_id} | {detail}" for page_id, detail in verification_errors] or ["None"])
    lines.extend([
        "",
        "Summary",
        "-------",
        f"Completed records: {completed_count}",
        f"Updated / planned: {len(updated)}",
        f"Already correct: {len(already_correct)}",
        f"Failures: {len(failures)}",
        f"Verification errors: {len(verification_errors)}",
        f"Finished (UTC): {datetime.now(timezone.utc).isoformat()}",
    ])
    _write_log(output_path, lines)
    print(f"Completed records: {completed_count}; updated/planned: {len(updated)}; failures: {len(failures)}; verification errors: {len(verification_errors)}.")
    print(f"Detailed log: {output_path}")
    if any(line.startswith("Run error:") for line in lines) or failures or verification_errors:
        raise RuntimeError("Current Page update did not pass; see the execution log.")
    return {
        "completed": completed_count,
        "updated_or_planned": len(updated),
        "already_correct": len(already_correct),
        "failures": len(failures),
        "verification_errors": len(verification_errors),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("dry-run", "apply"), default="dry-run")
    parser.add_argument("--log", type=Path, default=OUTPUT_PATH)
    args = parser.parse_args()
    try:
        run(args.mode, args.log)
    except Exception as exc:
        print(f"Books Current Page task failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
