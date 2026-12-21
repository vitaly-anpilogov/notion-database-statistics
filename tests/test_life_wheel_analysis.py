"""Tests for the detailed Life Wheel radar dataset."""
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
try:
    import requests  # noqa: F401
except ModuleNotFoundError:
    stub = types.ModuleType("requests")
    stub.RequestException = Exception
    stub.post = lambda *a, **k: (_ for _ in ()).throw(AssertionError("No HTTP in tests"))
    sys.modules["requests"] = stub

from notion_stats.adapters.life_wheel_analysis import build_life_wheel_analysis_data, CATEGORIES

class RadarFeedTests(unittest.TestCase):
    def test_includes_all_five_periods_categories_and_january_draft(self):
        names = list(CATEGORIES)
        directions = [{"id": f"d{i}", "properties": {"Направление": {"title": [{"plain_text": name}]}}} for i, name in enumerate(names)]
        ratings = []
        dates = [("2024-01-01", None), ("2025-07-16", None), ("2026-01-01", "Подтверждена"), ("2026-07-01", "Подтверждена"), ("2027-01-01", "Черновик")]
        for date, status in dates:
            for i, name in enumerate(names):
                props = {
                    "Дата оценки": {"date": {"start": date}},
                    "Направление": {"relation": [{"id": f"d{i}"}]},
                    "Оценка 0–10": {"number": 7},
                    "Целевое значение": {"number": 8},
                }
                if status:
                    props["Статус записи"] = {"select": {"name": status}}
                ratings.append({"properties": props})
        result = build_life_wheel_analysis_data(ratings, directions)
        self.assertEqual(len(result["periods"]), 5)
        self.assertEqual(len(result["periods"][-1]["directions"]), 20)
        self.assertEqual(result["periods"][-1]["date"], "2027-01-01")
        self.assertEqual({d["category"] for d in result["periods"][0]["directions"]}, set(CATEGORIES.values()))
        self.assertEqual(result["periods"][-1]["directions"][0]["score"], 7)

if __name__ == "__main__":
    unittest.main()
