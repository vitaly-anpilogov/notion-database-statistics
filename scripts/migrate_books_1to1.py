"""Migrate the four reviewed Books properties to their permanent properties."""

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from notion_stats.client import NotionClient  # noqa: E402


EXPECTED_TITLE = "Reading Book Tracker"
EXPECTED_RECORD_COUNT = 530
MAPPINGS = {
    "Pages (Review)": ("Total Pages", "number"),
    "Year (Review)": ("Published", "number"),
    "Genre (Review)": ("Genre", "multi_select"),
    "Meta-genre (Review)": ("Meta-genre", "select"),
}


def _title(database):
    parts = database.get("title") or []
    if isinstance(parts, str):
        return parts.strip()
    return "".join(item.get("plain_text") or "" for item in parts).strip()


def _read(page, name, kind):
    prop = (page.get("properties") or {}).get(name) or {}
    value = prop.get(kind)
    if kind == "multi_select":
        return sorted(item.get("name") for item in (value or []))
    if kind == "select":
        return (value or {}).get("name") if isinstance(value, dict) else None
    return value


def _equal(left, right, kind):
    if kind == "number":
        return left is not None and right is not None and float(left) == float(right)
    return left == right


def _preflight(data_source, database, pages, configured_id):
    if data_source.get("id") != configured_id:
        raise RuntimeError("Retrieved data source ID does not match the configured ID.")
    if _title(database).casefold() != EXPECTED_TITLE.casefold():
        raise RuntimeError(f"Unexpected parent database title: {_title(database)!r}.")
    schema = data_source.get("properties") or {}
    additions = {}
    option_sets = {"Genre": set(), "Meta-genre": set()}
    seen = set()
    for page in pages:
        page_id = page.get("id")
        if not page_id or page_id in seen:
            raise RuntimeError("A page is missing its ID or duplicate Page IDs were returned.")
        seen.add(page_id)
        props = page.get("properties") or {}
        for source, (target, kind) in MAPPINGS.items():
            source_prop = props.get(source) or {}
            if source_prop.get("type") != kind:
                raise RuntimeError(f"Page {page_id}, {source}: expected source type {kind}.")
            value = _read(page, source, kind)
            if value is None or value == []:
                raise RuntimeError(f"Page {page_id}, {source}: required source value is missing.")
            target_schema = schema.get(target)
            if target_schema and target_schema.get("type") != kind:
                raise RuntimeError(f"Target {target} has type {target_schema.get('type')!r}; expected {kind}.")
            if target in option_sets:
                option_sets[target].update(value if kind == "multi_select" else [value])

    for source, (target, kind) in MAPPINGS.items():
        if target not in schema:
            if target in option_sets:
                options = sorted(option_sets[target])
                additions[target] = {kind: {"options": [{"name": option} for option in options]}}
            else:
                raise RuntimeError(f"Required numeric target property {target!r} does not exist.")
        elif target in option_sets:
            existing = {
                item.get("name")
                for item in (schema[target].get(kind) or {}).get("options", [])
            }
            missing = sorted(option_sets[target] - existing)
            if missing:
                existing_options = (schema[target].get(kind) or {}).get("options", [])
                additions[target] = {kind: {"options": existing_options + [{"name": option} for option in missing]}}
    return additions


def _payload(page):
    props = page["properties"]
    payload = {}
    for source, (target, kind) in MAPPINGS.items():
        value = _read(page, source, kind)
        payload[target] = {kind: [{"name": name} for name in value] if kind == "multi_select" else ({"name": value} if kind == "select" else value)}
    return payload


def run(mode, client=None, data_source_id=None):
    token = os.environ.get("NOTION_TOKEN")
    data_source_id = data_source_id or os.environ.get("BOOKS_DATA_SOURCE_ID")
    if client is None:
        if not token:
            raise RuntimeError("NOTION_TOKEN is not configured.")
        client = NotionClient(token)
    if not data_source_id:
        raise RuntimeError("BOOKS_DATA_SOURCE_ID is not configured.")

    data_source = client.get_data_source(data_source_id)
    parent = data_source.get("parent") or {}
    database_id = parent.get("database_id") if parent.get("type") == "database_id" else None
    if not database_id:
        raise RuntimeError("Configured data source has no parent database ID.")
    database = client.get_database(database_id)
    pages = client.get_all_records(data_source_id)
    if len(pages) != EXPECTED_RECORD_COUNT:
        raise RuntimeError(f"Expected {EXPECTED_RECORD_COUNT} Books pages, retrieved {len(pages)}; no changes made.")
    schema_additions = _preflight(data_source, database, pages, data_source_id)
    print(f"Preflight complete: {len(pages)} pages; {len(schema_additions)} target schema properties/options need creation.")

    if mode == "dry-run":
        print(f"Dry run complete: would update {len(pages)} pages across {len(MAPPINGS)} properties. No changes made.")
        return {"total": len(pages), "updated": 0, "failures": 0, "verified": None}

    if schema_additions:
        client.update_data_source(data_source_id, schema_additions)
        print(f"Updated target schema: {len(schema_additions)} properties/options added or created.")

    updated = 0
    failures = []
    for index, page in enumerate(pages, start=1):
        page_id = page["id"]
        try:
            client.update_page_properties(page_id, _payload(page))
            updated += 1
        except Exception as exc:
            failures.append((page_id, str(exc)))
            print(f"UPDATE FAILED page_id={page_id}: {type(exc).__name__}")
        if index % 50 == 0 or index == len(pages):
            print(f"Progress: {index}/{len(pages)} pages processed; {updated} update responses successful; {len(failures)} failed.")

    verified_pages = client.get_all_records(data_source_id)
    verified_by_id = {page.get("id"): page for page in verified_pages}
    expected_by_id = {page["id"]: page for page in pages}
    verification_errors = []
    expected_ids = set(expected_by_id)
    observed_ids = set(verified_by_id)
    for page_id in sorted(expected_ids - observed_ids):
        verification_errors.append({"page_id": page_id, "property": "Page ID", "expected": "present", "actual": "missing"})
    for page_id in sorted(observed_ids - expected_ids):
        verification_errors.append({"page_id": page_id, "property": "Page ID", "expected": "absent", "actual": "unexpected"})
    if len(verified_pages) != EXPECTED_RECORD_COUNT or len(verified_by_id) != len(verified_pages):
        verification_errors.append({"page_id": "<database>", "property": "Page ID count/uniqueness", "expected": EXPECTED_RECORD_COUNT, "actual": len(verified_pages)})
    for page_id, original in expected_by_id.items():
        actual = verified_by_id.get(page_id)
        if actual is None:
            verification_errors.append({"page_id": page_id, "property": "page", "expected": "present", "actual": "missing"})
            continue
        for source, (target, kind) in MAPPINGS.items():
            expected_value = _read(original, source, kind)
            actual_value = _read(actual, target, kind)
            if not _equal(expected_value, actual_value, kind):
                detail = {"page_id": page_id, "property": target, "source_property": source, "expected": expected_value, "actual": actual_value}
                verification_errors.append(detail)
                print(f"VERIFY FAILED {detail}")

    verified = not failures and not verification_errors
    print(f"Final summary: total={len(pages)}, successful_updates={updated}, update_failures={len(failures)}, verification_failures={len(verification_errors)}, verified={'yes' if verified else 'no'}.")
    if not verified:
        raise RuntimeError("Migration or read-back verification failed.")
    return {"total": len(pages), "updated": updated, "failures": 0, "verified": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("dry-run", "apply"), required=True)
    args = parser.parse_args()
    try:
        run(args.mode)
    except Exception as exc:
        print(f"Migration failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
