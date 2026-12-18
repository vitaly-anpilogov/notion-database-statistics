"""Tests for the read-only GitHub Actions Books JSON exporter."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import export_books_json as exporter  # noqa: E402


class FakeClient:
    last_page_count = 3

    def get_data_source(self, data_source_id):
        return {
            "id": data_source_id,
            "object": "data_source",
            "parent": {"type": "database_id", "database_id": "db-1"},
            "properties": {"Title": {"type": "title"}, "Genre (Review)": {"type": "multi_select"}},
        }

    def get_database(self, database_id):
        return {"id": database_id, "title": [{"plain_text": "Reading Book Tracker"}]}

    def get_all_records(self, data_source_id):
        self.requested_source = data_source_id
        return [{
            "id": "page-1",
            "properties": {
                "Title": {"type": "title", "title": [{"plain_text": "Book One"}]},
                "Genre (Review)": {"type": "multi_select", "multi_select": [{"name": "Fiction"}]},
            },
        }]

    def update_data_source(self, *_args, **_kwargs):
        raise AssertionError("export must not change the schema")

    def update_page_properties(self, *_args, **_kwargs):
        raise AssertionError("export must not update pages")


class BooksJsonExportTests(unittest.TestCase):
    def test_export_contains_complete_schema_and_raw_pages(self):
        client = FakeClient()
        with tempfile.TemporaryDirectory() as temp_dir:
            destination = Path(temp_dir) / "export.json"
            result = exporter.run(destination, client=client, token="test-token", data_source_id="source-1")
            saved = json.loads(destination.read_text(encoding="utf-8"))
        self.assertEqual(client.requested_source, "source-1")
        self.assertEqual(result["record_count"], 1)
        self.assertEqual(result["query_pages"], 3)
        self.assertTrue(result["pagination_complete"])
        self.assertIn("Genre (Review)", saved["schema"])
        self.assertEqual(saved["records"][0]["page_id"], "page-1")
        self.assertEqual(saved["records"][0]["title"], "Book One")
        self.assertIn("notion_payload", saved["records"][0])

    def test_wrong_parent_database_is_rejected(self):
        client = FakeClient()
        client.get_database = lambda _id: {"title": [{"plain_text": "Other database"}]}
        with self.assertRaisesRegex(RuntimeError, "Unexpected parent database title"):
            exporter.build_export(client, "source-1")

    def test_missing_and_duplicate_page_ids_are_rejected(self):
        client = FakeClient()
        client.get_all_records = lambda _id: [{"id": "same"}, {"id": "same"}]
        with self.assertRaisesRegex(RuntimeError, "missing or duplicate Page IDs"):
            exporter.build_export(client, "source-1")


if __name__ == "__main__":
    unittest.main()
