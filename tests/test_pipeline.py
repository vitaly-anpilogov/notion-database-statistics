"""Mocked tests for the generic database update pipeline."""

import sys
import types
import unittest
from unittest.mock import Mock, patch
from pathlib import Path


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY_ROOT / "src"))

try:
    import requests  # noqa: F401
except ModuleNotFoundError:
    requests_stub = types.ModuleType("requests")
    requests_stub.RequestException = Exception
    requests_stub.post = lambda *args, **kwargs: (_ for _ in ()).throw(
        AssertionError("Pipeline tests must not make HTTP requests")
    )
    sys.modules["requests"] = requests_stub

from notion_stats.config import DATABASES  # noqa: E402
from notion_stats.adapters.books import build_books_data  # noqa: E402
from notion_stats.adapters.life_wheel import PERIODS  # noqa: E402


def safe_life_wheel_result():
    return {
        "periods": [
            {"date": date, "label": label, "status": status,
             "score": 100.0, "goal_percent": 100.0, "ideal_percent": 50.0}
            for date, label, status in PERIODS
        ],
        "updated_at": "2026-12-21T00:00:00+00:00",
    }
from notion_stats.pipeline import run_pipeline  # noqa: E402


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.environ = {
            "WISHLIST_DATA_SOURCE_ID": "wishlist-id",
            "COUNTRIES_DATA_SOURCE_ID": "countries-id",
            "BOOKS_DATA_SOURCE_ID": "books-id",
            "LIFE_WHEEL_DATA_SOURCE_ID": "life-wheel-id",
            "LIFE_WHEEL_DIRECTIONS_DATA_SOURCE_ID": "directions-id",
            "LIFE_WHEEL_ENCRYPTION_KEY": "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY=",
        }

    def test_processes_all_databases_with_configured_adapters_and_paths(self):
        client = Mock()
        books_records = [{"properties": {}}]
        client.get_all_records.side_effect = [["wishlist"], ["countries"], books_records, [{"id": "rating", "properties": {}}], [{"id": "direction", "properties": {}}]]
        status_adapter = Mock(side_effect=[{"feed": "wishlist"}, {"feed": "countries"}])
        books_result = build_books_data(books_records)
        books_adapter = Mock(return_value=books_result)
        writer = Mock()

        with patch("notion_stats.pipeline.build_life_wheel_analysis_data", return_value={"radar": True}), patch("notion_stats.pipeline.encrypt_life_wheel_data", return_value={"encrypted": True}):
            run_pipeline(
                client,
                adapters={"status_summary": status_adapter, "books": books_adapter, "life_wheel": Mock(return_value=safe_life_wheel_result())},
                environ=self.environ,
                writer=writer,
            )

        self.assertEqual(client.get_all_records.call_args_list, [
            unittest.mock.call("wishlist-id"),
            unittest.mock.call("countries-id"),
            unittest.mock.call("books-id"),
            unittest.mock.call("life-wheel-id"),
            unittest.mock.call("directions-id"),
        ])
        self.assertEqual(status_adapter.call_args_list, [
            unittest.mock.call(["wishlist"], property_name="Status", property_type="status"),
            unittest.mock.call(["countries"], property_name="Travel status", property_type="select"),
        ])
        books_adapter.assert_called_once_with(books_records)
        self.assertEqual(writer.call_args_list, [
            unittest.mock.call("public/stats.json", {"feed": "wishlist"}),
            unittest.mock.call("public/countries/stats.json", {"feed": "countries"}),
            unittest.mock.call("public/books/books-data.json", books_result),
            unittest.mock.call("public/life-wheel/life-wheel-data.json", safe_life_wheel_result()),
            unittest.mock.call("public/life-wheel/radar-data.enc.json", {"encrypted": True}),
        ])
        self.assertEqual(list(DATABASES), ["wishlist", "countries", "books", "life_wheel"])

    def test_missing_data_source_id_fails_before_any_fetch_or_write(self):
        client = Mock()
        writer = Mock()

        with self.assertRaisesRegex(ValueError, "Missing data source ID for Books"):
            run_pipeline(
                client,
                environ={
                    "WISHLIST_DATA_SOURCE_ID": "wishlist-id",
                    "COUNTRIES_DATA_SOURCE_ID": "countries-id",
                },
                writer=writer,
            )

        client.get_all_records.assert_not_called()
        writer.assert_not_called()

    def test_fetch_error_stops_pipeline_without_writing_failed_or_later_feeds(self):
        client = Mock()
        client.get_all_records.side_effect = [["wishlist"], RuntimeError("Notion unavailable")]
        status_adapter = Mock(return_value={"feed": "wishlist"})
        writer = Mock()

        with self.assertRaisesRegex(RuntimeError, "Notion unavailable"):
            run_pipeline(
                client,
                adapters={"status_summary": status_adapter, "books": Mock(), "life_wheel": Mock()},
                environ=self.environ,
                writer=writer,
            )

        self.assertEqual(client.get_all_records.call_count, 2)
        status_adapter.assert_called_once_with(
            ["wishlist"], property_name="Status", property_type="status"
        )
        writer.assert_called_once_with("public/stats.json", {"feed": "wishlist"})

    def test_adapter_error_does_not_write_or_continue(self):
        client = Mock()
        client.get_all_records.return_value = ["wishlist"]
        status_adapter = Mock(side_effect=RuntimeError("Adapter failed"))
        writer = Mock()

        with self.assertRaisesRegex(RuntimeError, "Adapter failed"):
            run_pipeline(
                client,
                adapters={"status_summary": status_adapter, "books": Mock(), "life_wheel": Mock()},
                environ=self.environ,
                writer=writer,
            )

        client.get_all_records.assert_called_once_with("wishlist-id")
        writer.assert_not_called()

    def test_write_error_stops_pipeline_before_fetching_next_database(self):
        client = Mock()
        client.get_all_records.return_value = ["wishlist"]
        writer = Mock(side_effect=OSError("disk full"))

        with self.assertRaisesRegex(OSError, "disk full"):
            run_pipeline(
                client,
                adapters={"status_summary": Mock(return_value={"feed": "wishlist"}), "books": Mock(), "life_wheel": Mock()},
                environ=self.environ,
                writer=writer,
            )

        client.get_all_records.assert_called_once_with("wishlist-id")
        writer.assert_called_once_with("public/stats.json", {"feed": "wishlist"})

    def test_books_feed_validation_blocks_secret_values_before_writing(self):
        client = Mock()
        client.get_all_records.return_value = []
        result = build_books_data([])
        result["updated_at"] = "fixture-notion-token-value"
        writer = Mock()

        with self.assertRaisesRegex(ValueError, "secret value"):
            run_pipeline(
                client,
                databases={"books": DATABASES["books"]},
                adapters={"books": Mock(return_value=result)},
                environ={
                    "BOOKS_DATA_SOURCE_ID": "books-id",
                    "NOTION_TOKEN": "fixture-notion-token-value",
                },
                writer=writer,
            )

        writer.assert_not_called()


if __name__ == "__main__":
    unittest.main()
