"""Mocked tests for the Completed-books Current Page workflow script."""

import copy
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import complete_books_current_page as task  # noqa: E402


def page(page_id, title, status, current, total):
    return {
        "id": page_id,
        "properties": {
            "Title": {"type": "title", "title": [{"plain_text": title}]},
            "Status": {"type": "status", "status": {"name": status}},
            "Current Page": {"type": "number", "number": current},
            "Total Pages": {"type": "number", "number": total},
        },
    }


class FakeClient:
    def __init__(self):
        self.data_source = {
            "id": "source-1",
            "parent": {"type": "database_id", "database_id": "db-1"},
            "properties": {
                "Status": {"type": "status"},
                "Current Page": {"type": "number"},
                "Total Pages": {"type": "number"},
            },
        }
        self.pages = [
            page("p1", "Finished Book", "Completed", 120, 250),
            page("p2", "Currently Reading", "Reading", 70, 300),
            page("p3", "Already Complete", "Completed", 80, 80),
        ]
        self.last_page_count = 1
        self.updated = []

    def get_data_source(self, _data_source_id):
        return self.data_source

    def get_database(self, _database_id):
        return {"title": [{"plain_text": "Reading Book Tracker"}]}

    def get_all_records(self, _data_source_id):
        return copy.deepcopy(self.pages)

    def update_page_properties(self, page_id, properties):
        self.updated.append(page_id)
        for item in self.pages:
            if item["id"] == page_id:
                item["properties"]["Current Page"]["number"] = properties["Current Page"]["number"]


class CompleteBooksCurrentPageTests(unittest.TestCase):
    def test_dry_run_lists_changes_without_writing(self):
        client = FakeClient()
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "run.log"
            summary = task.run("dry-run", path, client, "test-token", "source-1")
            log = path.read_text(encoding="utf-8")
        self.assertEqual(client.updated, [])
        self.assertEqual(summary["updated_or_planned"], 1)
        self.assertIn("p1 | Finished Book | Current Page: 120 → 250", log)
        self.assertIn("p3 | Already Complete", log)
        self.assertNotIn("p2 | Currently Reading", log)

    def test_apply_updates_only_completed_and_logs_success(self):
        client = FakeClient()
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "run.log"
            summary = task.run("apply", path, client, "test-token", "source-1")
            log = path.read_text(encoding="utf-8")
        self.assertEqual(client.updated, ["p1"])
        self.assertEqual(summary["updated_or_planned"], 1)
        self.assertEqual(summary["verification_errors"], 0)
        self.assertIn("p1 | Finished Book | Current Page: 120 → 250", log)
        self.assertIn("Verification errors\n-------------------\nNone", log)
        self.assertEqual(client.pages[1]["properties"]["Current Page"]["number"], 70)

    def test_missing_total_pages_stops_before_updates_and_writes_log(self):
        client = FakeClient()
        client.pages[0]["properties"]["Total Pages"]["number"] = None
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "run.log"
            with self.assertRaisesRegex(RuntimeError, "execution log"):
                task.run("apply", path, client, "test-token", "source-1")
            log = path.read_text(encoding="utf-8")
        self.assertEqual(client.updated, [])
        self.assertIn("no pages were updated", log)


if __name__ == "__main__":
    unittest.main()
