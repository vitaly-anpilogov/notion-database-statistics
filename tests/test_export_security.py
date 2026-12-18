"""Security checks for local Books export and diagnostic logging."""

import contextlib
import io
import os
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT))

try:
    import requests  # noqa: F401
except ModuleNotFoundError:
    requests_stub = types.ModuleType("requests")
    requests_stub.RequestException = Exception
    requests_stub.post = lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("Security tests must not make HTTP requests")
    )
    requests_stub.get = requests_stub.post
    sys.modules["requests"] = requests_stub

import requests  # noqa: E402

if not hasattr(requests, "get"):
    requests.get = lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("Security tests must not make HTTP requests")
    )

import diagnose_books  # noqa: E402
import export_books  # noqa: E402


class ExportSecurityTests(unittest.TestCase):
    def test_full_export_workflow_uses_dedicated_read_only_json_exporter(self):
        workflow = ROOT / ".github/workflows/export-books-json.yml"
        self.assertTrue(workflow.exists())
        self.assertIn("/work/books-enrichment/", (ROOT / ".gitignore").read_text())
        workflow_text = "\n".join(
            path.read_text(encoding="utf-8")
            for path in (ROOT / ".github/workflows").glob("*.yml")
        )
        self.assertNotIn("python export_books.py", workflow_text)
        self.assertIn("python scripts/export_books_json.py", workflow_text)
        self.assertIn("actions/upload-artifact@v4", workflow.read_text(encoding="utf-8"))
        self.assertIn("retention-days: 1", (ROOT / ".github/workflows/update.yml").read_text())

    def test_full_export_refuses_to_run_in_github_actions(self):
        with patch.dict(os.environ, {
            "GITHUB_ACTIONS": "true",
            "NOTION_TOKEN": "test-secret",
            "BOOKS_DATA_SOURCE_ID": "test-data-source",
        }), patch.object(export_books.NotionClient, "get_all_records") as fetch:
            with self.assertRaisesRegex(RuntimeError, "local-only"):
                export_books.run_export()
        fetch.assert_not_called()

    def test_diagnostics_logs_only_aggregate_counts(self):
        private_strings = (
            "Personal Book Title",
            "Personal Author Name",
            "Private Review Text",
            "https://s3.example.test/file?X-Amz-Signature=secret",
            "11111111-1111-4111-8111-111111111111",
            "notion-test-token-value",
        )
        schema = {
            "properties": {
                "Review Notes": {"type": "rich_text"},
                "Private Category": {"type": "select", "select": {"options": [{"name": "Private Review Text"}]}},
                "Total Pages": {"type": "number"},
            },
        }
        pages = [{
            "id": private_strings[4],
            "url": "https://www.notion.so/private-page",
            "properties": {
                "Title": {"title": [{"plain_text": private_strings[0]}]},
                "Author": {"rich_text": [{"plain_text": private_strings[1]}]},
                "Review Notes": {"rich_text": [{"plain_text": private_strings[2]}]},
                "Private Category": {"select": {"name": private_strings[2]}},
                "Total Pages": {"number": 123},
            },
        }]

        class Response:
            def __init__(self, value):
                self.value = value

            def raise_for_status(self):
                return None

            def json(self):
                return self.value

        with patch.dict(os.environ, {
            "NOTION_TOKEN": private_strings[5],
            "BOOKS_DATA_SOURCE_ID": "test-data-source",
        }), patch.object(diagnose_books.requests, "get", return_value=Response(schema)), \
             patch.object(diagnose_books.requests, "post", return_value=Response({
                 "results": pages, "has_more": False,
             })), contextlib.redirect_stdout(io.StringIO()) as stdout:
            result = diagnose_books.main()

        self.assertEqual(result, 0)
        log = stdout.getvalue()
        self.assertIn("Total records: 1", log)
        for private_value in private_strings:
            self.assertNotIn(private_value, log)
        self.assertNotIn("Review Notes", log)
        self.assertNotIn("Private Category", log)


if __name__ == "__main__":
    unittest.main()
