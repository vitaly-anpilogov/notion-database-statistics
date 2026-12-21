"""Detailed Life Wheel analysis feed for the two dashboards."""
from datetime import datetime, timezone
from notion_stats.adapters.life_wheel import EXPECTED_DIRECTIONS, SCORE_PROPERTY, GOAL_PROPERTY, DATE_PROPERTY, RELATION_PROPERTY, STATUS_PROPERTY

CONFIRMED_DATES = ("2024-01-01", "2025-07-16", "2026-01-01", "2026-07-01")

def _title(record):
    for prop in (record.get("properties") or {}).values():
        if prop.get("type") == "title" or "title" in prop:
            return "".join(x.get("plain_text", "") for x in (prop.get("title") or []))
    return ""

def build_life_wheel_analysis_data(rating_records, direction_records):
    names = {r.get("id"): _title(r) for r in direction_records}
    if len(names) != EXPECTED_DIRECTIONS or any(not name for name in names.values()):
        raise ValueError("Life Wheel direction reference must contain 20 named directions.")
    periods = []
    for period_date in CONFIRMED_DATES:
        rows = []
        for record in rating_records:
            props = record.get("properties") or {}
            value = ((props.get(DATE_PROPERTY) or {}).get("date") or {}).get("start")
            if not isinstance(value, str) or value[:10] != period_date:
                continue
            status = ((props.get(STATUS_PROPERTY) or {}).get("select") or {}).get("name")
            if period_date.startswith("2026") and status != "Подтверждена":
                continue
            relations = (props.get(RELATION_PROPERTY) or {}).get("relation") or []
            if len(relations) != 1:
                raise ValueError("Each rating must relate to exactly one direction.")
            direction_id = relations[0].get("id")
            if direction_id not in names:
                raise ValueError("Rating refers to a direction outside the reference database.")
            score = (props.get(SCORE_PROPERTY) or {}).get("number")
            goal = (props.get(GOAL_PROPERTY) or {}).get("number")
            if type(score) not in (int, float) or type(goal) not in (int, float):
                raise ValueError("Rating and goal must be numeric.")
            if not 0 <= score <= 10 or not 0 <= goal <= 10:
                raise ValueError("Rating and goal must be between 0 and 10.")
            rows.append({"name": names[direction_id], "score": score, "goal": goal})
        if len(rows) != EXPECTED_DIRECTIONS or len({r["name"] for r in rows}) != EXPECTED_DIRECTIONS:
            raise ValueError(f"Life Wheel period {period_date} must contain 20 unique directions.")
        periods.append({"date": period_date, "directions": sorted(rows, key=lambda x: x["name"])})
    return {"periods": periods, "updated_at": datetime.now(timezone.utc).isoformat()}
