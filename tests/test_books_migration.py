"""Tests for the 1:1 Books migration without live Notion access."""

import copy
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "src"))

import migrate_books_1to1 as migration  # noqa: E402


def make_page():
    return {
        "id": "page-1",
        "properties": {
            "Pages (Review)": {"type": "number", "number": 321},
            "Total Pages": {"type": "number", "number": 100},
            "Year (Review)": {"type": "number", "number": 1924},
            "Published": {"type": "number", "number": 1900},
            "Genre (Review)": {"type": "multi_select", "multi_select": [{"name": "Fiction"}, {"name": "Mystery"}]},
            "Genre": {"type": "multi_select", "multi_select": [{"name": "Fiction"}]},
            "Meta-genre (Review)": {"type": "select", "select": {"name": "Fiction"}},
            "Meta-genre": {"type": "select", "select": {"name": "Nonfiction"}},
        },
    }


def make_schema():
    return {
        "Pages (Review)": {"type": "number", "number": {}},
        "Total Pages": {"type": "number", "number": {}},
        "Year (Review)": {"type": "number", "number": {}},
        "Published": {"type": "number", "number": {}},
        "Genre (Review)": {"type": "multi_select", "multi_select": {"options": []}},
        "Genre": {"type": "multi_select", "multi_select": {"options": [{"name": "Fiction"}]}},
        "Meta-genre (Review)": {"type": "select", "select": {"options": []}},
        "Meta-genre": {"type": "select", "select": {"options": [{"name": "Nonfiction"}]}},
    }


class FakeClient:
    def __init__(self):
        self.data_source = {"id": "source-1", "parent": {"type": "database_id", "database_id": "db-1"}, "properties": make_schema()}
        self.database = {"title": [{"plain_text": "Reading Book Tracker"}]}
        self.pages = [make_page()]
        self.writes = []

    def get_data_source(self, _id):
        return self.data_source

    def get_database(self, _id):
        return self.database

    def get_all_records(self, _id):
        return copy.deepcopy(self.pages)

    def update_data_source(self, _id, properties):
        self.writes.append(("schema", properties))
        for name, value in properties.items():
            self.data_source["properties"][name] = {"type": next(iter(value)), **value}

    def update_page_properties(self, page_id, properties):
        self.writes.append(("page", page_id, properties))
        for page in self.pages:
            if page["id"] == page_id:
                for name, value in properties.items():
                    kind, content = next(iter(value.items()))
                    page["properties"][name] = {"type": kind, kind: content}


class BooksMigrationTests(unittest.TestCase):
    def test_dry_run_is_read_only(self):
        client = FakeClient()
        with patch.object(migration, "EXPECTED_RECORD_COUNT", 1):
            result = migration.run("dry-run", client=client, data_source_id="source-1")
        self.assertEqual(result["total"], 1)
        self.assertEqual(client.writes, [])

    def test_apply_adds_options_updates_and_verifies(self):
        client = FakeClient()
        with patch.object(migration, "EXPECTED_RECORD_COUNT", 1):
            result = migration.run("apply", client=client, data_source_id="source-1")
        self.assertTrue(result["verified"])
        self.assertEqual(result["updated"], 1)
        self.assertEqual(client.pages[0]["properties"]["Total Pages"]["number"], 321)
        self.assertEqual(client.pages[0]["properties"]["Published"]["number"], 1924)
        self.assertEqual(migration._read(client.pages[0], "Genre", "multi_select"), ["Fiction", "Mystery"])
        self.assertEqual(migration._read(client.pages[0], "Meta-genre", "select"), "Fiction")
        self.assertEqual([entry[0] for entry in client.writes], ["schema", "page"])

    def test_preflight_rejects_wrong_database_identity(self):
        client = FakeClient()
        client.database["title"] = [{"plain_text": "Books"}]
        with patch.object(migration, "EXPECTED_RECORD_COUNT", 1):
            with self.assertRaisesRegex(RuntimeError, "Unexpected parent database title"):
                migration.run("dry-run", client=client, data_source_id="source-1")
        self.assertEqual(client.writes, [])


if __name__ == "__main__":
    unittest.main()
