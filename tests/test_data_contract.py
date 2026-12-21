"""Contract tests for the published dashboard data feeds."""

import contextlib
import io
import os
import sys
import types
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY_ROOT / "src"))
sys.path.insert(0, str(REPOSITORY_ROOT))

# The contract tests exercise pure payload transformations and never call HTTP.
# Keep them runnable in a clean Python environment without installing requests.
try:
    import requests  # noqa: F401
except ModuleNotFoundError:
    requests_stub = types.ModuleType("requests")

    class RequestException(Exception):
        pass

    def forbidden_http_call(*args, **kwargs):
        raise AssertionError("Contract tests must not make HTTP requests")

    requests_stub.RequestException = RequestException
    requests_stub.post = forbidden_http_call
    sys.modules["requests"] = requests_stub

import update  # noqa: E402
from notion_stats.adapters.books import validate_public_books_data  # noqa: E402
from notion_stats.adapters.life_wheel import PERIODS, build_life_wheel_data  # noqa: E402


def status_record(name, color="gray", property_name="Status", property_type="status"):
    value = None if name is None else {"name": name, "color": color}
    return {"properties": {property_name: {property_type: value}}}


def book_record(
    *, status="To Read", pages=None, published=None, finished=None,
    progress=None, title=None, author=None, cover=None,
):
    properties = {}
    if status is not ...:
        properties["Status"] = {"status": None if status is None else {"name": status}}
    if pages is not ...:
        properties["Total Pages"] = {"number": pages}
    if published is not ...:
        properties["Published"] = {"number": published}
    if finished is not ...:
        properties["Date Finished"] = {"date": None if finished is None else {"start": finished}}
    if progress is not ...:
        properties["Progress %"] = {"formula": {"number": progress}}
    if title is not ...:
        properties["Title"] = {"title": title or []}
    if author is not ...:
        properties["Author"] = {"rich_text": author or []}
    if cover is not ...:
        properties["Cover Image"] = {"files": cover or []}
    return {"properties": properties}


def life_wheel_records():
    records = []
    for date, _label, status in PERIODS:
        for index in range(20):
            records.append({
                "id": f"page-{date}-{index}",
                "properties": {
                    "Дата оценки": {"date": {"start": date}},
                    "Направление": {"relation": [{"id": f"direction-{index}"}]},
                    "Оценка 0–10": {"number": 5},
                    "Целевое значение": {"number": 8},
                    "Идеальное значение": {"number": 10},
                    "Статус записи": {"select": {"name": "Черновик" if status == "draft" else "Подтверждена"}},
                },
            })
    return records


class DashboardDataContractTests(unittest.TestCase):
    def assert_updated_at(self, result):
        self.assertIsInstance(result["updated_at"], str)
        timestamp = datetime.fromisoformat(result["updated_at"])
        self.assertIsNotNone(timestamp.tzinfo)

    def test_wishlist_status_contract_and_percentages(self):
        records = [
            status_record("Want to Read", "blue"),
            status_record("Want to Read", "blue"),
            status_record("Reading", "yellow"),
            {"properties": {"Status": {"status": None}}},
        ]

        result = update.build_status_stats(records, "Status", "status")

        self.assertEqual(set(result), {"total", "status", "statuses", "updated_at"})
        self.assertEqual(result["total"], 4)
        self.assertEqual(result["status"], {"Want to Read": 2, "Reading": 1, "Unknown": 1})
        self.assertEqual(result["statuses"], [
            {"name": "Want to Read", "count": 2, "percent": 50.0, "color": "blue"},
            {"name": "Reading", "count": 1, "percent": 25.0, "color": "yellow"},
            {"name": "Unknown", "count": 1, "percent": 25.0, "color": "gray"},
        ])
        self.assertNotIn("percentage", result["statuses"][0])
        self.assertIs(type(result["total"]), int)
        for item in result["statuses"]:
            self.assertEqual(set(item), {"name", "count", "percent", "color"})
            self.assertIs(type(item["name"]), str)
            self.assertIs(type(item["count"]), int)
            self.assertIs(type(item["percent"]), float)
            self.assertIs(type(item["color"]), str)
        self.assert_updated_at(result)

    def test_countries_status_contract_and_percentages(self):
        records = [
            status_record("Visited", "green", "Travel status", "select"),
            status_record("Visited", "green", "Travel status", "select"),
            status_record("Planned", "yellow", "Travel status", "select"),
            {"properties": {"Travel status": {"select": None}}},
            {"properties": {}},
        ]

        result = update.build_status_stats(records, "Travel status", "select")

        self.assertEqual(set(result), {"total", "status", "statuses", "updated_at"})
        self.assertEqual(result["total"], 5)
        self.assertEqual(result["status"], {"Visited": 2, "Planned": 1, "Unknown": 2})
        self.assertEqual(result["statuses"], [
            {"name": "Visited", "count": 2, "percent": 40.0, "color": "green"},
            {"name": "Planned", "count": 1, "percent": 20.0, "color": "yellow"},
            {"name": "Unknown", "count": 2, "percent": 40.0, "color": "gray"},
        ])
        self.assertNotIn("percentage", result["statuses"][0])
        self.assert_updated_at(result)

    def test_books_full_contract_and_boundaries(self):
        records = [
            book_record(status="To Read", pages=1, published=1800),
            book_record(status="Reading", pages=100, published=1801, progress=0.25,
                        title=[{"plain_text": "Alpha"}], author=[{"plain_text": "A"}],
                        cover=[{"file": {"url": "https://example.test/cover.jpg"}}]),
            book_record(status="Reading", pages=101, published=1850, progress=None,
                        title=[], author=[]),
            book_record(status="Completed", pages=200, published=1851, finished="2024-01-02"),
            book_record(status="Completed", pages=201, published=1900, finished="2024-02-03"),
            book_record(status="Unknown", pages=300, published=1901),
            book_record(status=None, pages=301, published=1950),
            book_record(status="Reading", pages=500, published=1951),
            book_record(status="To Read", pages=501, published=2000, finished="2024-03-04"),
            book_record(status="To Read", pages=0, published=2010),
            book_record(status="Paused", pages="invalid", published=2021),
        ]

        result = update.build_books_data(records)

        self.assertEqual(set(result), {
            "total", "status", "metrics", "length_distribution",
            "publication_timeline", "genres", "genre_configured", "meta_genres",
            "meta_genre_configured", "updated_at",
        })
        self.assertEqual(result["total"], 11)
        self.assertEqual(result["status"], {
            "To Read": 3, "Reading": 3, "Completed": 2,
            "Unknown": 2, "Paused": 1,
        })
        self.assertEqual(result["metrics"], {
            "total_pages": 2205,
            "books_with_pages": 9,
            "average_pages": 245.0,
            "longest_book": 501,
            "books_with_finish_date": 3,
        })
        self.assertEqual(result["length_distribution"], [
            {"label": "≤ 100", "count": 2},
            {"label": "101–200", "count": 2},
            {"label": "201–300", "count": 2},
            {"label": "301–500", "count": 2},
            {"label": "> 500", "count": 1},
        ])
        self.assertEqual(result["publication_timeline"], [
            {"label": "Before 1800", "count": 1},
            {"label": "1801–1850", "count": 2},
            {"label": "1851–1900", "count": 2},
            {"label": "1901–1950", "count": 2},
            {"label": "1951–2000", "count": 2},
            {"label": "2001–2010", "count": 1},
            {"label": "2021–2024+", "count": 1},
        ])
        self.assertEqual(result["genres"], [])
        self.assertFalse(result["genre_configured"])
        self.assertEqual(result["meta_genres"], [])
        self.assertFalse(result["meta_genre_configured"])
        self.assertNotIn("currently_reading", result)
        self.assertNotIn("Alpha", str(result))
        self.assertNotIn("https://example.test/cover.jpg", str(result))
        self.assertIs(type(result["total"]), int)
        self.assertEqual(set(result["metrics"]), {
            "total_pages", "books_with_pages", "average_pages", "longest_book",
            "books_with_finish_date",
        })
        for key in ("total_pages", "books_with_pages", "longest_book", "books_with_finish_date"):
            self.assertIs(type(result["metrics"][key]), int)
        self.assertIs(type(result["metrics"]["average_pages"]), float)
        for item in result["length_distribution"]:
            self.assertEqual(set(item), {"label", "count"})
            self.assertIs(type(item["label"]), str)
            self.assertIs(type(item["count"]), int)
        for item in result["publication_timeline"]:
            self.assertEqual(set(item), {"label", "count"})
            self.assertIs(type(item["count"]), int)
        self.assert_updated_at(result)

    def test_empty_inputs_have_explicit_contracts(self):
        status_result = update.build_status_stats([], "Status", "status")
        self.assertEqual(status_result["total"], 0)
        self.assertEqual(status_result["status"], {})
        self.assertEqual(status_result["statuses"], [])
        self.assert_updated_at(status_result)

        books_result = update.build_books_data([])
        self.assertEqual(books_result["total"], 0)
        self.assertEqual(books_result["status"], {"To Read": 0, "Reading": 0, "Completed": 0})
        self.assertEqual(books_result["metrics"], {
            "total_pages": 0, "books_with_pages": 0, "average_pages": 0,
            "longest_book": 0, "books_with_finish_date": 0,
        })
        self.assertEqual(books_result["length_distribution"], [
            {"label": "≤ 100", "count": 0},
            {"label": "101–200", "count": 0},
            {"label": "201–300", "count": 0},
            {"label": "301–500", "count": 0},
            {"label": "> 500", "count": 0},
        ])
        self.assertEqual(books_result["publication_timeline"], [])
        self.assertEqual(books_result["genres"], [])
        self.assertFalse(books_result["genre_configured"])
        self.assertEqual(books_result["meta_genres"], [])
        self.assertFalse(books_result["meta_genre_configured"])
        self.assert_updated_at(books_result)

    def test_books_genres_use_only_the_dedicated_property(self):
        records = [
            {"properties": {
                "Status": {"type": "status", "status": {"name": "Reading"}},
                "Genre": {"type": "multi_select", "multi_select": [
                    {"name": "Fantasy"}, {"name": "Adventure"},
                ]},
                "Why to Read": {"type": "rich_text", "rich_text": [
                    {"plain_text": "Mystery recommendation"},
                ]},
            }},
        ]
        result = update.build_books_data(records)
        self.assertEqual(result["genres"], [
            {"name": "Adventure", "count": 1},
            {"name": "Fantasy", "count": 1},
        ])
        self.assertTrue(result["genre_configured"])
        self.assertNotIn("Mystery recommendation", str(result))
        self.assertEqual(validate_public_books_data(result, records), result)

    def test_meta_genres_are_sorted_and_percent_uses_full_library_total(self):
        records = [
            {"properties": {"Meta-genre": {"type": "select", "select": {"name": "Fiction"}}, "Meta-genre (Review)": {"type": "select", "select": {"name": "Fiction"}}}},
            {"properties": {"Meta-genre": {"type": "select", "select": {"name": "Fiction"}}, "Meta-genre (Review)": {"type": "select", "select": {"name": "Fiction"}}}},
            {"properties": {"Meta-genre": {"type": "select", "select": {"name": "Poetry"}}, "Meta-genre (Review)": {"type": "select", "select": {"name": "Poetry"}}}},
            {"properties": {"Meta-genre": {"type": "select", "select": None}, "Meta-genre (Review)": {"type": "select", "select": None}}},
            {"properties": {"Status": {"type": "status", "status": {"name": "Reading"}}}},
        ]
        result = update.build_books_data(records)
        self.assertEqual(result["total"], 5)
        self.assertEqual(result["meta_genres"], [
            {"name": "Fiction", "count": 2, "percent": 40.0},
            {"name": "Poetry", "count": 1, "percent": 20.0},
        ])
        self.assertTrue(result["meta_genre_configured"])
        self.assertEqual(validate_public_books_data(result, records), result)

        invalid = {**result, "meta_genres": [
            {"name": "Fiction", "count": 2, "percent": 66.7},
        ]}
        with self.assertRaisesRegex(ValueError, "meta_genres contains invalid"):
            validate_public_books_data(invalid, records)

    def test_allowed_meta_genre_label_can_match_unrelated_book_text(self):
        records = [{"properties": {
            "Title": {"type": "title", "title": [{"plain_text": "Fiction"}]},
            "Author": {"type": "rich_text", "rich_text": [{"plain_text": "History"}]},
            "Meta-genre": {"type": "select", "select": {"name": "Fiction"}},
        }}]
        result = update.build_books_data(records)
        self.assertEqual(result["meta_genres"], [{"name": "Fiction", "count": 1, "percent": 100.0}])
        self.assertEqual(validate_public_books_data(result, records), result)

    def test_meta_genre_dashboard_is_registered_and_uses_books_feed(self):
        page = (REPOSITORY_ROOT / "public/books/meta-genres.html").read_text(encoding="utf-8")
        index = (REPOSITORY_ROOT / "public/books/README.txt").read_text(encoding="utf-8")
        self.assertIn("/books/meta-genres.html", index)
        self.assertIn("fetch('books-data.json", page)
        self.assertIn("data.meta_genres", page)
        self.assertIn("item.percent", page)
        self.assertIn("data.meta_genre_configured", page)

    def test_books_public_validator_rejects_record_fields_and_source_leaks(self):
        safe = update.build_books_data([])
        for unsafe in (
            {**safe, "currently_reading": []},
            {**safe, "metrics": {**safe["metrics"], "notes": []}},
            {**safe, "genres": [{"name": "Fantasy", "count": 1, "page_id": "abc"}]},
            {**safe, "publication_timeline": [{"title": "Private Title", "count": 1}]},
        ):
            with self.subTest(unsafe=unsafe):
                with self.assertRaisesRegex(ValueError, "allowlist|aggregate"):
                    validate_public_books_data(unsafe)

        source = [{"id": "page-identifier", "properties": {
            "Title": {"type": "title", "title": [{"plain_text": "Private Title"}]},
            "Status": {"type": "status", "status": {"name": "Reading"}},
        }}]
        leaked_label = {**safe, "total": 1, "status": {"Private Title": 1}}
        with self.assertRaisesRegex(ValueError, "source record text"):
            validate_public_books_data(leaked_label, source)
        with self.assertRaisesRegex(ValueError, "secret value"):
            validate_public_books_data(safe, secret_values=("To Read",),)

    def test_life_wheel_aggregate_contract_and_privacy(self):
        records = life_wheel_records()
        result = build_life_wheel_data(records)
        self.assertEqual(len(result["periods"]), 5)
        self.assertEqual(set(result), {"periods", "updated_at"})
        self.assertEqual(result["periods"][0]["score"], 100.0)
        self.assertEqual(result["periods"][0]["goal_percent"], 62.5)
        self.assertEqual(result["periods"][0]["ideal_percent"], 50.0)
        self.assertNotIn("direction-", str(result))
        self.assertNotIn("page-", str(result))

    def test_main_writes_the_four_public_json_paths(self):
        with patch.object(update, "NOTION_TOKEN", "test-token"), \
             patch.dict(os.environ, {
                 "WISHLIST_DATA_SOURCE_ID": "wishlist-id",
                 "COUNTRIES_DATA_SOURCE_ID": "countries-id",
                 "BOOKS_DATA_SOURCE_ID": "books-id",
                 "LIFE_WHEEL_DATA_SOURCE_ID": "life-wheel-id",
                 "LIFE_WHEEL_DIRECTIONS_DATA_SOURCE_ID": "directions-id",
                 "LIFE_WHEEL_ENCRYPTION_KEY": "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY=",
             }), \
             patch.object(update.NOTION_CLIENT, "get_all_records", side_effect=[[], [], [], life_wheel_records(), [{"id": "direction-0", "properties": {}}]]) as fetch, \
             patch("notion_stats.pipeline.build_life_wheel_analysis_data", return_value={"radar": True}), \
             patch("notion_stats.pipeline.encrypt_life_wheel_data", return_value={"encrypted": True}), \
             patch.object(update, "write_json") as write, \
             contextlib.redirect_stdout(io.StringIO()):
            update.main()

        self.assertEqual(fetch.call_args_list[0].args, ("wishlist-id",))
        self.assertEqual(fetch.call_args_list[1].args, ("countries-id",))
        self.assertEqual(fetch.call_args_list[2].args, ("books-id",))
        self.assertEqual(fetch.call_args_list[3].args, ("life-wheel-id",))
        self.assertEqual(fetch.call_args_list[4].args, ("directions-id",))
        self.assertEqual([call.args[0] for call in write.call_args_list], [
            "public/stats.json",
            "public/countries/stats.json",
            "public/books/books-data.json",
            "public/life-wheel/life-wheel-data.json",
            "public/life-wheel/radar-data.enc.json",
        ])
        self.assertEqual(REPOSITORY_ROOT / "public/stats.json", Path("public/stats.json").resolve())
        self.assertEqual(REPOSITORY_ROOT / "public/countries/stats.json", Path("public/countries/stats.json").resolve())
        self.assertEqual(REPOSITORY_ROOT / "public/books/books-data.json", Path("public/books/books-data.json").resolve())
        self.assertEqual(REPOSITORY_ROOT / "public/life-wheel/life-wheel-data.json", Path("public/life-wheel/life-wheel-data.json").resolve())


if __name__ == "__main__":
    unittest.main()
