"""Mocked tests for Books workbook parsing, updates, pagination and reconciliation."""

import json
import io
import os
import sys
import tempfile
import types
import unittest
import zipfile
from pathlib import Path
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

try:
    import requests  # noqa: F401
except ModuleNotFoundError:
    requests = types.ModuleType("requests")
    requests.RequestException = Exception
    requests.post = lambda *a, **k: (_ for _ in ()).throw(AssertionError("unexpected network request"))
    requests.request = requests.post
    sys.modules["requests"] = requests

from notion_stats import books_enrichment as books  # noqa: E402
from notion_stats.client import NotionClient  # noqa: E402
import update_books  # noqa: E402


HEADERS = ["Page ID", "Название", "Автор", "Published (Review)", "Total Pages (Review)", "Genre (Review)", "Meta-genre (Review)"]
DICTIONARY = [("Жанр", "Novel"), ("Жанр", "Memoir"), ("Метажанр", "Fiction"), ("Метажанр", "Nonfiction")]


def make_workbook(path, count=2, duplicate=False, blank=None):
    values = [HEADERS]
    for i in range(count):
        page_id = "page-0" if duplicate and i else f"page-{i}"
        row = [page_id, f"Book {i}", f"Author {i}", str(2000 + i), str(100 + i), "Novel; Memoir", "Fiction"]
        if blank == i:
            row[3] = ""
        values.append(row)
    dictionary = [["Тип", "Значение", "Пояснение"], *[[kind, value, ""] for kind, value in DICTIONARY]]
    ns = books.MAIN_NS
    relns = books.PKG_REL_NS
    def sheet_xml(rows):
        xml_rows = []
        for ri, row in enumerate(rows, 1):
            cells = []
            for ci, value in enumerate(row, 1):
                col = ""
                n = ci
                while n:
                    n, rem = divmod(n - 1, 26)
                    col = chr(65 + rem) + col
                address = f"{col}{ri}"
                if value == "":
                    cells.append(f'<c r="{address}"/>')
                else:
                    text = str(value).replace("&", "&amp;").replace("<", "&lt;")
                    cells.append(f'<c r="{address}" t="inlineStr"><is><t>{text}</t></is></c>')
            xml_rows.append(f'<row r="{ri}">{"".join(cells)}</row>')
        return f'<worksheet xmlns="{ns}"><sheetData>{"".join(xml_rows)}</sheetData></worksheet>'
    workbook = f'<workbook xmlns="{ns}" xmlns:r="{books.REL_NS}"><sheets><sheet name="К обновлению" sheetId="1" r:id="rId1"/><sheet name="Словари" sheetId="2" r:id="rId2"/></sheets></workbook>'
    rels = f'<Relationships xmlns="{relns}"><Relationship Id="rId1" Target="worksheets/sheet1.xml"/><Relationship Id="rId2" Target="worksheets/sheet2.xml"/></Relationships>'
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("xl/workbook.xml", workbook)
        zf.writestr("xl/_rels/workbook.xml.rels", rels)
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml(values))
        zf.writestr("xl/worksheets/sheet2.xml", sheet_xml(dictionary))


class BooksEnrichmentTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / "source.xlsx"

    def tearDown(self):
        self.temp.cleanup()

    def test_xlsx_parsing_and_genre_splitting(self):
        make_workbook(self.path)
        rows, dictionaries = books.load_review_workbook(self.path)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["Genre (Review)"], ["Novel", "Memoir"])
        self.assertEqual(rows[1]["Year (Review)"], 2001)
        self.assertEqual(dictionaries["Жанр"], {"Novel", "Memoir"})

    def test_duplicate_page_ids_rejected(self):
        make_workbook(self.path, duplicate=True)
        with self.assertRaisesRegex(ValueError, "Duplicate Page IDs"):
            books.load_review_workbook(self.path)

    def test_missing_source_value_rejected(self):
        make_workbook(self.path, blank=0)
        with self.assertRaisesRegex(ValueError, "no value"):
            books.load_review_workbook(self.path)

    def test_schema_creation_and_additive_options(self):
        make_workbook(self.path)
        rows, _ = books.load_review_workbook(self.path)
        additions = books.schema_additions({}, rows)
        self.assertEqual(set(additions), set(books.REVIEW_FIELDS))
        current = {"Genre (Review)": {"type": "multi_select", "multi_select": {"options": [{"name": "Existing", "color": "blue"}]}}}
        addition = books.schema_additions(current, rows)
        options = addition["Genre (Review)"]["multi_select"]["options"]
        self.assertEqual({x["name"] for x in options}, {"Existing", "Novel", "Memoir"})

    def test_page_id_matching_and_exact_discrepancy(self):
        make_workbook(self.path)
        rows, _ = books.load_review_workbook(self.path)
        props = {}
        for name, value in rows[0].items():
            if name not in books.REVIEW_FIELDS:
                continue
            kind = books.REVIEW_FIELDS[name][0]
            if kind == "multi_select":
                props[name] = {"type": kind, kind: [{"name": x} for x in value]}
            elif kind == "select":
                props[name] = {"type": kind, kind: {"name": value}}
            else:
                props[name] = {"type": kind, kind: value}
        result = books.reconcile(rows, [{"id": "page-0", "properties": props}, {"id": "other", "properties": {}}])
        self.assertEqual(result["missing_page_ids"], ["page-1"])
        self.assertEqual(result["unexpected_page_ids"], ["other"])
        self.assertEqual(result["discrepancies"], [])

    def test_id_reconciliation_reports_sets_duplicates_and_title_author_differences(self):
        source = [
            {"page_id": "a", "source_title": "Book A", "source_author": "Author A"},
            {"page_id": "b", "source_title": "Book B", "source_author": "Author B"},
            {"page_id": "b", "source_title": "Book B", "source_author": "Author B"},
        ]
        notion = [
            {"id": "a", "properties": {"Title": {"type": "title", "title": [{"plain_text": "Book X"}]}, "Author": {"type": "rich_text", "rich_text": [{"plain_text": "Author X"}]}}},
            {"id": "a", "properties": {"Title": {"type": "title", "title": [{"plain_text": "Book X"}]}, "Author": {"type": "rich_text", "rich_text": [{"plain_text": "Author X"}]}}},
            {"id": "c", "properties": {}},
        ]
        result = books.id_reconciliation(source, notion)
        self.assertEqual(result["excel_total"], 3)
        self.assertEqual(result["notion_total"], 3)
        self.assertEqual(result["matched_page_ids"], 1)
        self.assertEqual(result["missing_page_ids"], ["b"])
        self.assertEqual(result["extra_page_ids"], ["c"])
        self.assertEqual(result["excel_duplicate_ids"], ["b"])
        self.assertEqual(result["notion_duplicate_ids"], ["a"])
        self.assertEqual([x["field"] for x in result["title_author_discrepancies"]], ["Title", "Author"])

    def test_title_and_author_comparison_normalizes_unicode_and_outer_whitespace(self):
        source = [{"page_id": "same", "source_title": "Cafe\u0301 Book", "source_author": "\u00a0Ren\u00e9e Writer\u00a0"}]
        notion = [{"id": "same", "properties": {
            "Title": {"type": "title", "title": [{"plain_text": " \u00a0Caf\u00e9 Book\u00a0 "}]},
            "Author": {"type": "rich_text", "rich_text": [{"plain_text": "Rene\u0301e Writer "}]},
        }}]
        result = books.id_reconciliation(source, notion)
        self.assertEqual(result["title_author_discrepancies"], [])

    def test_update_payload_uses_individual_multi_select_options(self):
        row = {"Year (Review)": 1999, "Pages (Review)": 250, "Genre (Review)": ["Novel", "Memoir"], "Meta-genre (Review)": "Fiction"}
        payload = books.page_update_payload(row)
        self.assertEqual(payload["Genre (Review)"], {"multi_select": [{"name": "Novel"}, {"name": "Memoir"}]})

    def test_existing_client_methods_use_expected_notion_routes(self):
        client = NotionClient("test-token")
        response = SimpleNamespace(json=lambda: {"ok": True}, status_code=200, headers={})
        response.raise_for_status = lambda: None
        with patch.object(requests, "request", return_value=response) as request:
            client.get_data_source("source")
            client.get_database("database")
            client.update_data_source("source", {"X": {"number": {"format": "number"}}})
            client.update_page_properties("page", {"X": {"number": 1}})
            client.get_page("page")
        self.assertEqual([call.args[1] for call in request.call_args_list], [
            f"{client.base_url}/data_sources/source", f"{client.base_url}/databases/database",
            f"{client.base_url}/data_sources/source", f"{client.base_url}/pages/page",
            f"{client.base_url}/pages/page",
        ])

    def test_pagination_follows_all_cursors(self):
        client = NotionClient("test-token")
        class Response:
            status_code = 200
            headers = {}
            ok = True
            def __init__(self, data): self.data = data
            def raise_for_status(self): return None
            def json(self): return self.data
        responses = [Response({"results": [{"id": "a"}], "has_more": True, "next_cursor": "cursor"}), Response({"results": [{"id": "b"}], "has_more": False})]
        with patch.object(requests, "post", side_effect=responses) as post, patch("notion_stats.client.time.sleep"):
            records = client.get_all_records("source")
        self.assertEqual([item["id"] for item in records], ["a", "b"])
        self.assertEqual(client.last_page_count, 2)
        self.assertEqual(post.call_count, 2)

    def test_readback_reconciliation_detects_value_difference(self):
        make_workbook(self.path, count=1)
        rows, _ = books.load_review_workbook(self.path)
        props = {name: {"type": kind, kind: value if kind in ("number",) else None} for name, (kind, _) in books.REVIEW_FIELDS.items() for value in [rows[0][name]]}
        props["Year (Review)"]["number"] = 1900
        props["Pages (Review)"]["number"] = rows[0]["Pages (Review)"]
        props["Genre (Review)"]["multi_select"] = [{"name": x} for x in rows[0]["Genre (Review)"]]
        props["Meta-genre (Review)"]["select"] = {"name": rows[0]["Meta-genre (Review)"]}
        result = books.reconcile(rows, [{"id": "page-0", "properties": props}])
        self.assertEqual(result["discrepancies"][0]["property"], "Year (Review)")

    def test_full_export_preserves_schema_empty_properties_and_raw_payload(self):
        page = {"id": "page-0", "properties": {"Name": {"type": "title", "title": [{"plain_text": "Book"}]}}}
        paths = books.export_records([page], self.temp.name, "report", {"Name": {}, "Empty Field": {"type": "rich_text"}})
        self.assertEqual(len(paths), 4)
        with zipfile.ZipFile(paths[0]) as exported:
            xml = exported.read("xl/worksheets/sheet1.xml").decode()
        self.assertIn("Empty Field", xml)
        data = json.loads(paths[2].read_text())
        self.assertEqual(data["records"][0]["notion_payload"], page)

    def test_dry_run_never_calls_write_methods(self):
        make_workbook(self.path, count=530)
        pages = [{"id": f"page-{i}", "properties": {}} for i in range(530)]
        fake = SimpleNamespace(
            get_data_source=lambda _id: {"object": "data_source", "id": "source-id-1234567890", "parent": {"type": "database_id", "database_id": "database-id-1234567890"}, "properties": {}},
            get_database=lambda _id: {"object": "database", "id": _id, "title": [{"type": "text", "plain_text": "  rEading Book Tracker  "}]},
            get_all_records=lambda _id: pages,
            last_page_count=6,
            update_data_source=lambda *a: self.fail("schema write in dry run"),
            update_page_properties=lambda *a: self.fail("page write in dry run"),
        )
        args = SimpleNamespace(workbook=self.path, output_dir=Path(self.temp.name), apply=False, permissions_confirmed=False)
        output = io.StringIO()
        with patch.dict(os.environ, {"NOTION_TOKEN": "secret", "BOOKS_DATA_SOURCE_ID": "source-id-1234567890"}), patch.object(update_books, "NotionClient", return_value=fake), redirect_stdout(output):
            self.assertEqual(update_books.run(args), 0)
        diagnostic = output.getvalue()
        self.assertIn("Configured data source ID: source-i…7890", diagnostic)
        self.assertIn("Data source object type: data_source", diagnostic)
        self.assertIn("Parent object type: database_id", diagnostic)
        self.assertIn("Parent object ID: database…7890", diagnostic)
        self.assertIn("Parent database title: rEading Book Tracker", diagnostic)
        self.assertIn("Books identity check: passed", diagnostic)

    def test_reconcile_only_reads_records_when_database_title_differs(self):
        make_workbook(self.path, count=530)
        pages = [{
            "id": f"page-{i}",
            "properties": {
                "Title": {"type": "title", "title": [{"plain_text": f"Book {i}"}]},
                "Author": {"type": "rich_text", "rich_text": [{"plain_text": f"Author {i}"}]},
            },
        } for i in range(530)]
        fake = SimpleNamespace(
            get_data_source=lambda _id: {"object": "data_source", "id": "source", "parent": {"type": "database_id", "database_id": "db"}},
            get_database=lambda _id: {"object": "database", "title": [{"plain_text": "Reading Book Tracker"}]},
            get_all_records=lambda _id: pages,
            last_page_count=6,
            update_data_source=lambda *a: self.fail("schema write in reconciliation"),
            update_page_properties=lambda *a: self.fail("page write in reconciliation"),
        )
        output_path = Path(self.temp.name) / "Books_Notion_ID_Reconciliation.md"
        args = SimpleNamespace(workbook=self.path, output_dir=Path(self.temp.name), apply=False, reconcile_only=True, permissions_confirmed=False, reconciliation_report=output_path)
        with patch.dict(os.environ, {"NOTION_TOKEN": "secret", "BOOKS_DATA_SOURCE_ID": "source"}), patch.object(update_books, "NotionClient", return_value=fake):
            self.assertEqual(update_books.run(args), 0)
        report = output_path.read_text(encoding="utf-8")
        self.assertIn("Parent database title: **Reading Book Tracker**", report)
        self.assertIn("Page IDs present in both: **530**", report)
        self.assertIn("Excel Page IDs missing from Notion: **0**", report)
        self.assertIn("Notion Page IDs absent from Excel: **0**", report)

    def test_non_books_parent_title_fails_identity_check(self):
        calls = []
        fake = SimpleNamespace(get_database=lambda database_id: calls.append(database_id) or {
            "object": "database", "title": [{"text": {"content": "Reading Archive"}}],
        })
        output = io.StringIO()
        source = {"object": "data_source", "parent": {"type": "database_id", "database_id": "db-1234567890123456"}}
        with redirect_stdout(output):
            title, passed = update_books._database_parent_identity(fake, source, "source-1234567890123456")
        self.assertEqual(calls, ["db-1234567890123456"])
        self.assertEqual(title, "Reading Archive")
        self.assertFalse(passed)
        self.assertIn("Books identity check: failed", output.getvalue())

    def test_expected_parent_database_title_passes(self):
        fake = SimpleNamespace(get_database=lambda _id: {"title": [{"plain_text": "Reading Book Tracker"}]})
        _title, passed = update_books._database_parent_identity(
            fake,
            {"object": "data_source", "parent": {"type": "database_id", "database_id": "db"}},
            "source",
        )
        self.assertTrue(passed)

    def test_books_parent_title_fails(self):
        fake = SimpleNamespace(get_database=lambda _id: {"title": [{"plain_text": "Books"}]})
        _title, passed = update_books._database_parent_identity(
            fake,
            {"object": "data_source", "parent": {"type": "database_id", "database_id": "db"}},
            "source",
        )
        self.assertFalse(passed)


if __name__ == "__main__":
    unittest.main()
