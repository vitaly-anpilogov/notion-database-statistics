"""Privacy and calculation tests for the Life Wheel public feed."""

import sys
import types
import unittest
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

try:
    import requests  # noqa: F401
except ModuleNotFoundError:
    requests_stub = types.ModuleType("requests")
    requests_stub.RequestException = Exception
    requests_stub.post = lambda *args, **kwargs: (_ for _ in ()).throw(
        AssertionError("Tests must not make HTTP requests")
    )
    sys.modules["requests"] = requests_stub

from notion_stats.adapters.life_wheel import (  # noqa: E402
    PERIODS,
    build_life_wheel_data,
    validate_public_life_wheel_data,
)


def make_period(date, score, goal, status=None):
    rows = []
    for index in range(20):
        properties = {
            "Дата оценки": {"date": {"start": date}},
            "Оценка 0–10": {"number": score},
            "Целевое значение": {"number": goal},
            "Идеальное значение": {"number": 10},
            "Направление": {"relation": [{"id": f"direction-{date}-{index}"}]},
        }
        if status:
            properties["Статус записи"] = {"select": {"name": status}}
        rows.append({"id": f"page-{date}-{index}", "url": f"https://notion.test/{date}/{index}", "properties": properties})
    return rows


class LifeWheelAdapterTests(unittest.TestCase):
    def test_builds_five_aggregate_periods_and_allows_over_target_percent(self):
        rows = []
        rows += make_period("2024-01-01", 5, 5)
        rows += make_period("2025-07-16", 6, 5)
        rows += make_period("2026-01-01", 7, 5, "Подтверждена")
        rows += make_period("2026-07-01", 8, 5, "Подтверждена")
        rows += make_period("2027-01-01", 9, 5, "Черновик")

        result = build_life_wheel_data(rows)
        validate_public_life_wheel_data(result, rows)

        self.assertEqual(len(result["periods"]), 5)
        self.assertEqual(result["periods"][0]["score"], 100)
        self.assertEqual(result["periods"][1]["goal_percent"], 120)
        self.assertEqual(result["periods"][4]["status"], "draft")
        self.assertEqual(set(result), {"periods", "updated_at"})
        self.assertEqual(set(result["periods"][0]), {
            "date", "label", "status", "score", "goal_percent", "ideal_percent"
        })

    def test_excludes_zero_goals_from_goal_denominator(self):
        rows = make_period("2024-01-01", 5, 5)
        for row in rows[1:]:
            row["properties"]["Целевое значение"]["number"] = 0
        rows += make_period("2025-07-16", 5, 5)
        rows += make_period("2026-01-01", 5, 5, "Подтверждена")
        rows += make_period("2026-07-01", 5, 5, "Подтверждена")
        rows += make_period("2027-01-01", 5, 5, "Черновик")
        result = build_life_wheel_data(rows)
        self.assertEqual(result["periods"][0]["goal_percent"], 100)

    def test_rejects_missing_or_duplicate_direction(self):
        rows = []
        for date, _, status in PERIODS:
            rows.extend(make_period(date, 5, 5, "Черновик" if status == "draft" else ("Подтверждена" if date.startswith("2026") else None)))
        rows[0]["properties"]["Направление"]["relation"] = rows[1]["properties"]["Направление"]["relation"]
        with self.assertRaisesRegex(ValueError, "duplicate or missing"):
            build_life_wheel_data(rows)

    def test_rejects_wrong_record_count(self):
        rows = []
        for date, _, status in PERIODS:
            rows.extend(make_period(date, 5, 5, "Черновик" if status == "draft" else ("Подтверждена" if date.startswith("2026") else None)))
        rows.pop()
        with self.assertRaisesRegex(ValueError, "exactly 20"):
            build_life_wheel_data(rows)

    def test_rejects_non_draft_january_2027(self):
        rows = []
        for date, _, status in PERIODS:
            rows.extend(make_period(date, 5, 5, "Подтверждена" if date == "2027-01-01" else ("Подтверждена" if date.startswith("2026") else None)))
        with self.assertRaisesRegex(ValueError, "draft records only"):
            build_life_wheel_data(rows)

    def test_public_allowlist_rejects_personal_fields_and_identifiers(self):
        rows = []
        for date, _, status in PERIODS:
            rows.extend(make_period(date, 5, 5, "Черновик" if status == "draft" else ("Подтверждена" if date.startswith("2026") else None)))
        result = build_life_wheel_data(rows)
        result["comments"] = ["private comment"]
        with self.assertRaisesRegex(ValueError, "allowlist"):
            validate_public_life_wheel_data(result, rows)

    def test_pipeline_writes_nothing_when_secret_leaks(self):
        rows = []
        for date, _, status in PERIODS:
            rows.extend(make_period(date, 5, 5, "Черновик" if status == "draft" else ("Подтверждена" if date.startswith("2026") else None)))
        result = build_life_wheel_data(rows)
        result["updated_at"] = "fixture-secret"
        client = Mock()
        client.get_all_records.return_value = rows
        from notion_stats.config import DATABASES
        from notion_stats.pipeline import run_pipeline
        writer = Mock()
        with self.assertRaisesRegex(ValueError, "secret value"):
            run_pipeline(
                client,
                databases={"life_wheel": DATABASES["life_wheel"]},
                adapters={"life_wheel": Mock(return_value=result)},
                environ={"LIFE_WHEEL_DATA_SOURCE_ID": "source-id", "LIFE_WHEEL_DIRECTIONS_DATA_SOURCE_ID": "directions-id", "LIFE_WHEEL_ENCRYPTION_KEY": "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY=", "NOTION_TOKEN": "fixture-secret"},
                writer=writer,
            )
        writer.assert_not_called()


if __name__ == "__main__":
    unittest.main()
