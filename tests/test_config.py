"""Tests for the centralized database configuration."""

import contextlib
import io
import os
import runpy
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY_ROOT / "src"))
sys.path.insert(0, str(REPOSITORY_ROOT))

try:
    import requests  # noqa: F401
except ModuleNotFoundError:
    requests_stub = types.ModuleType("requests")
    requests_stub.RequestException = Exception
    requests_stub.post = lambda *args, **kwargs: (_ for _ in ()).throw(
        AssertionError("Configuration tests must not make HTTP requests")
    )
    sys.modules["requests"] = requests_stub

import update  # noqa: E402
from notion_stats.config import DATABASES  # noqa: E402


class DatabaseConfigTests(unittest.TestCase):
    def test_database_names_variables_paths_and_adapters(self):
        self.assertEqual(list(DATABASES), ["wishlist", "countries", "books", "life_wheel"])

        self.assertEqual(DATABASES["wishlist"].internal_name, "wishlist")
        self.assertEqual(DATABASES["wishlist"].name, "Wishlist")
        self.assertEqual(DATABASES["wishlist"].data_source_id_env, "WISHLIST_DATA_SOURCE_ID")
        self.assertEqual(DATABASES["wishlist"].output_json_path, "public/stats.json")
        self.assertEqual(DATABASES["wishlist"].adapter_id, "status_summary")
        self.assertEqual(dict(DATABASES["wishlist"].adapter_options), {
            "property_name": "Status",
            "property_type": "status",
        })

        self.assertEqual(DATABASES["countries"].internal_name, "countries")
        self.assertEqual(DATABASES["countries"].name, "Countries")
        self.assertEqual(DATABASES["countries"].data_source_id_env, "COUNTRIES_DATA_SOURCE_ID")
        self.assertEqual(DATABASES["countries"].output_json_path, "public/countries/stats.json")
        self.assertEqual(DATABASES["countries"].adapter_id, "status_summary")
        self.assertEqual(dict(DATABASES["countries"].adapter_options), {
            "property_name": "Travel status",
            "property_type": "select",
        })

        self.assertEqual(DATABASES["books"].internal_name, "books")
        self.assertEqual(DATABASES["books"].name, "Books")
        self.assertEqual(DATABASES["books"].data_source_id_env, "BOOKS_DATA_SOURCE_ID")
        self.assertEqual(DATABASES["books"].output_json_path, "public/books/books-data.json")
        self.assertEqual(DATABASES["books"].adapter_id, "books")
        self.assertEqual(dict(DATABASES["books"].adapter_options), {})

        self.assertEqual(DATABASES["life_wheel"].internal_name, "life_wheel")
        self.assertEqual(DATABASES["life_wheel"].name, "Life Wheel")
        self.assertEqual(DATABASES["life_wheel"].data_source_id_env, "LIFE_WHEEL_DATA_SOURCE_ID")
        self.assertEqual(DATABASES["life_wheel"].output_json_path, "public/life-wheel/life-wheel-data.json")
        self.assertEqual(DATABASES["life_wheel"].adapter_id, "life_wheel")
        self.assertEqual(dict(DATABASES["life_wheel"].adapter_options), {})

    def test_main_fails_before_fetch_when_data_source_id_is_missing(self):
        with patch.object(update, "NOTION_TOKEN", "test-token"), \
             patch.dict(os.environ, {
                 "WISHLIST_DATA_SOURCE_ID": "",
                 "COUNTRIES_DATA_SOURCE_ID": "countries-id",
                 "BOOKS_DATA_SOURCE_ID": "books-id",
                 "LIFE_WHEEL_DATA_SOURCE_ID": "life-wheel-id",
                 "LIFE_WHEEL_DIRECTIONS_DATA_SOURCE_ID": "directions-id",
                 "LIFE_WHEEL_ENCRYPTION_KEY": "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY=",
             }), \
             patch.object(update.NOTION_CLIENT, "get_all_records") as fetch:
            with self.assertRaisesRegex(ValueError, "Missing data source ID for Wishlist"):
                update.main()

        fetch.assert_not_called()

    def test_update_module_keeps_direct_execution_entrypoint(self):
        with patch.dict(os.environ, {"NOTION_TOKEN": ""}):
            with self.assertRaisesRegex(ValueError, "Missing NOTION_TOKEN"):
                runpy.run_path(str(REPOSITORY_ROOT / "update.py"), run_name="__main__")

    def test_main_keeps_database_processing_order(self):
        events = []
        from notion_stats import pipeline

        original_status_builder = pipeline.ADAPTERS["status_summary"]
        original_books_builder = pipeline.ADAPTERS["books"]

        def fetch(source_id):
            events.append(("fetch", source_id))
            return [{"id": source_id, "properties": {}}] if source_id in ("life-wheel-id", "directions-id") else []

        def build_status(records, property_name, property_type):
            events.append(("status", property_name, property_type))
            return original_status_builder(records, property_name, property_type)

        def build_books(records):
            events.append(("books",))
            return original_books_builder(records)

        def build_life_wheel(records):
            from notion_stats.adapters.life_wheel import PERIODS
            return {
                "periods": [
                    {"date": date, "label": label, "status": status,
                     "score": 100.0, "goal_percent": 100.0, "ideal_percent": 50.0}
                    for date, label, status in PERIODS
                ],
                "updated_at": "2026-12-21T00:00:00+00:00",
            }

        def write(path, data):
            events.append(("write", path))

        with patch.object(update, "NOTION_TOKEN", "test-token"), \
             patch.dict(os.environ, {
                 "WISHLIST_DATA_SOURCE_ID": "wishlist-id",
                 "COUNTRIES_DATA_SOURCE_ID": "countries-id",
                 "BOOKS_DATA_SOURCE_ID": "books-id",
                 "LIFE_WHEEL_DATA_SOURCE_ID": "life-wheel-id",
                 "LIFE_WHEEL_DIRECTIONS_DATA_SOURCE_ID": "directions-id",
                 "LIFE_WHEEL_ENCRYPTION_KEY": "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY=",
             }), \
             patch.object(update.NOTION_CLIENT, "get_all_records", side_effect=fetch), \
             patch.object(pipeline, "build_life_wheel_analysis_data", return_value={"radar": True}), \
             patch.object(pipeline, "encrypt_life_wheel_data", return_value={"encrypted": True}), \
             patch.dict(pipeline.ADAPTERS, {
                 "status_summary": build_status,
                 "books": build_books,
                 "life_wheel": build_life_wheel,
             }), \
             patch.object(update, "write_json", side_effect=write), \
             contextlib.redirect_stdout(io.StringIO()):
            update.main()

        self.assertEqual(events, [
            ("fetch", "wishlist-id"),
            ("status", "Status", "status"),
            ("write", "public/stats.json"),
            ("fetch", "countries-id"),
            ("status", "Travel status", "select"),
            ("write", "public/countries/stats.json"),
            ("fetch", "books-id"),
            ("books",),
            ("write", "public/books/books-data.json"),
            ("fetch", "life-wheel-id"),
            ("write", "public/life-wheel/life-wheel-data.json"),
            ("fetch", "directions-id"),
            ("write", "public/life-wheel/radar-data.enc.json"),
        ])


if __name__ == "__main__":
    unittest.main()
