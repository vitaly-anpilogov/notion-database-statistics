"""Mocked tests for the strictly read-only Books finalization audit."""

import csv
import io
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "temp_books_finalization"))
sys.path.insert(0, str(ROOT / "src"))

try:
    import requests  # noqa: F401
except ModuleNotFoundError:
    requests = types.ModuleType("requests")
    requests.RequestException = Exception
    requests.post = lambda *a, **k: (_ for _ in ()).throw(AssertionError("unexpected network request"))
    requests.request = requests.post
    sys.modules["requests"] = requests

import audit_books_finalization as audit  # noqa: E402


def sample_schema():
    return {
        "Pages (Review)": {"type": "number", "number": {"format": "number"}},
        "Total Pages": {"type": "number", "number": {"format": "number"}},
        "Year (Review)": {"type": "number", "number": {"format": "number"}},
        "Published": {"type": "number", "number": {"format": "number"}},
        "Genre (Review)": {"type": "multi_select", "multi_select": {"options": [{"name": "Fiction"}]}},
        "Genre": {"type": "multi_select", "multi_select": {"options": [{"name": "Fiction"}]}},
        "Meta-genre (Review)": {"type": "select", "select": {"options": [{"name": "Fiction"}]}},
        "Meta-genre": {"type": "select", "select": {"options": [{"name": "Fiction"}, {"name": "Nonfiction"}]}},
    }


def page(page_id, title, props):
    return {"id": page_id, "properties": {
        "Title": {"type": "title", "title": [{"plain_text": title}]},
        **props,
    }}


class BooksFinalizationAuditTests(unittest.TestCase):
    def test_audit_compares_values_blanks_types_options_and_backup(self):
        fields = {
            "Pages (Review)": {"type": "number", "number": 240},
            "Total Pages": {"type": "number", "number": 200},
            "Year (Review)": {"type": "number", "number": 1920},
            "Published": {"type": "number", "number": 1919},
            "Genre (Review)": {"type": "multi_select", "multi_select": [{"name": "Fiction"}, {"name": "Memoir"}]},
            "Genre": {"type": "multi_select", "multi_select": [{"name": "Fiction"}]},
            "Meta-genre (Review)": {"type": "select", "select": {"name": "Fiction"}},
            "Meta-genre": {"type": "select", "select": {"name": "Nonfiction"}},
        }
        blank_review = {
            "Pages (Review)": {"type": "number", "number": None},
            "Total Pages": {"type": "number", "number": 321},
            "Year (Review)": {"type": "number", "number": None},
            "Published": {"type": "number", "number": 2001},
            "Genre (Review)": {"type": "multi_select", "multi_select": []},
            "Genre": {"type": "multi_select", "multi_select": [{"name": "Memoir"}]},
            "Meta-genre (Review)": {"type": "select", "select": None},
            "Meta-genre": {"type": "select", "select": {"name": "Fiction"}},
        }
        source = {"object": "data_source", "id": "source-id-0123456789", "parent": {"type": "database_id", "database_id": "db-0123456789012345"}, "properties": sample_schema()}
        database = {"object": "database", "title": [{"plain_text": "Reading Book Tracker"}]}
        review_rows = [
            {"page_id": "p1", "Pages (Review)": 240, "Year (Review)": 1920, "Genre (Review)": ["Fiction", "Memoir"], "Meta-genre (Review)": "Fiction"},
            {"page_id": "p2", "Pages (Review)": 999, "Year (Review)": 2000, "Genre (Review)": ["Memoir"], "Meta-genre (Review)": "Nonfiction"},
        ]
        snapshot = audit.audit_snapshot(source, database, [page("p1", "Book One", fields), page("p2", "Book Two", blank_review)], 2, source["id"], review_rows)

        self.assertEqual(snapshot["record_count"], 2)  # Audit does not hard-code 530.
        self.assertTrue(snapshot["identity_check_passed"])
        self.assertEqual(snapshot["schema_type_issues"], [])
        self.assertEqual(snapshot["field_summary"]["Pages (Review)"]["changed_if_applied"], 1)
        self.assertEqual(snapshot["field_summary"]["Pages (Review)"]["preserve_target_due_to_empty_review"], 1)
        self.assertEqual(snapshot["missing_target_select_options"]["Genre (Review)"], ["Memoir"])
        # Four permanent-property differences, one missing option, and four
        # workbook-to-Review mismatches on the second record.
        self.assertEqual(len(snapshot["discrepancies"]), 9)
        self.assertEqual(len(snapshot["workbook_review_value_discrepancies"]), 4)
        self.assertEqual(len(snapshot["backup_records"][0]["properties"]), 8)

    def test_artifacts_contain_backup_schema_csv_and_timestamp(self):
        source = {"object": "data_source", "id": "source", "parent": {"type": "database_id", "database_id": "db"}, "properties": sample_schema()}
        snapshot = audit.audit_snapshot(source, {"title": [{"plain_text": "Reading Book Tracker"}]}, [], 1, "source")
        with tempfile.TemporaryDirectory() as temp_dir:
            audit.write_artifacts(snapshot, sample_schema(), temp_dir)
            path = Path(temp_dir)
            backup = json.loads((path / "Books_Finalization_Backup.json").read_text())
            schema = json.loads((path / "Books_Finalization_Schema.json").read_text())
            with (path / "Books_Finalization_Discrepancies.csv").open(encoding="utf-8-sig", newline="") as handle:
                csv_rows = list(csv.DictReader(handle))
            self.assertEqual(backup["record_count"], 0)
            self.assertIn("Genre", schema["schema"])
            self.assertEqual(csv_rows, [])
            self.assertEqual((path / "Books_Finalization_Run_Timestamp.txt").read_text().strip(), snapshot["generated_at_utc"])
            self.assertTrue((path / "Books_Finalization_Audit_Report.md").is_file())

    def test_run_uses_read_methods_only_and_never_mutators(self):
        source = {"object": "data_source", "id": "source", "parent": {"type": "database_id", "database_id": "db"}, "properties": sample_schema()}
        fake = SimpleNamespace(
            get_data_source=lambda _id: source,
            get_database=lambda _id: {"title": [{"plain_text": "Reading Book Tracker"}]},
            get_all_records=lambda _id: [],
            last_page_count=1,
            update_data_source=lambda *a: self.fail("audit attempted schema update"),
            update_page_properties=lambda *a: self.fail("audit attempted page update"),
        )
        with tempfile.TemporaryDirectory() as temp_dir, patch.dict(os.environ, {"NOTION_TOKEN": "test-secret", "BOOKS_DATA_SOURCE_ID": "source"}), patch.object(audit, "NotionClient", return_value=fake):
            result = audit.run(temp_dir)
            self.assertTrue(result["identity_check_passed"])


if __name__ == "__main__":
    unittest.main()
