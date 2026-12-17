"""Tests for dashboard JSON file writing."""

import sys
import types
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory


REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY_ROOT / "src"))

try:
    import requests  # noqa: F401
except ModuleNotFoundError:
    requests_stub = types.ModuleType("requests")
    requests_stub.RequestException = Exception
    requests_stub.post = lambda *args, **kwargs: (_ for _ in ()).throw(
        AssertionError("Output tests must not make HTTP requests")
    )
    sys.modules["requests"] = requests_stub

from notion_stats.output import write_json  # noqa: E402


class OutputTests(unittest.TestCase):
    def test_creates_directories_and_preserves_json_serialization_format(self):
        with TemporaryDirectory() as directory:
            output_path = Path(directory) / "nested" / "feed.json"
            write_json(str(output_path), {"status": "ok", "title": "Книга"})
            self.assertEqual(
                output_path.read_text(encoding="utf-8"),
                '{\n  "status": "ok",\n  "title": "Книга"\n}',
            )

    def test_serialization_error_does_not_truncate_existing_file(self):
        with TemporaryDirectory() as directory:
            output_path = Path(directory) / "feed.json"
            output_path.write_text("existing data", encoding="utf-8")

            with self.assertRaises(TypeError):
                write_json(str(output_path), {"invalid": object()})

            self.assertEqual(output_path.read_text(encoding="utf-8"), "existing data")

    def test_filesystem_error_is_reported_with_output_path(self):
        with TemporaryDirectory() as directory:
            blocker = Path(directory) / "not-a-directory"
            blocker.write_text("file", encoding="utf-8")
            output_path = blocker / "feed.json"

            with self.assertRaisesRegex(OSError, str(output_path)):
                write_json(str(output_path), {"status": "ok"})


if __name__ == "__main__":
    unittest.main()
