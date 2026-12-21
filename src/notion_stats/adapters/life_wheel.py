"""Aggregate-only public metrics for the Life Wheel dashboard.

No direction names, page IDs, comments, goals, or individual scores are emitted.
All source rows remain in memory and only five period-level aggregates are written.
"""

from datetime import datetime, timezone
import json
import re


PERIODS = (
    ("2024-01-01", "01.01.2024", "confirmed"),
    ("2025-07-16", "16.07.2025", "confirmed"),
    ("2026-01-01", "01.01.2026", "confirmed"),
    ("2026-07-01", "01.07.2026", "confirmed"),
    ("2027-01-01", "01.01.2027", "draft"),
)
EXPECTED_DIRECTIONS = 20
SCORE_PROPERTY = "Оценка 0–10"
GOAL_PROPERTY = "Целевое значение"
IDEAL_PROPERTY = "Идеальное значение"
DATE_PROPERTY = "Дата оценки"
RELATION_PROPERTY = "Направление"
STATUS_PROPERTY = "Статус записи"

PUBLIC_KEYS = {"periods", "updated_at"}
PERIOD_KEYS = {"date", "label", "status", "score", "goal_percent", "ideal_percent"}


def _number(properties, name):
    prop = properties.get(name) or {}
    value = prop.get("number")
    if value is None:
        raise ValueError(f"Life Wheel source is missing a required numeric value: {name}.")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"Life Wheel source contains an invalid numeric value: {name}.")
    return float(value)


def _date(properties):
    value = ((properties.get(DATE_PROPERTY) or {}).get("date") or {}).get("start")
    return value[:10] if isinstance(value, str) else None


def _status(properties):
    selected = (properties.get(STATUS_PROPERTY) or {}).get("select") or {}
    return selected.get("name") if isinstance(selected, dict) else None


def _direction_ids(properties):
    relation = (properties.get(RELATION_PROPERTY) or {}).get("relation") or []
    return [item.get("id") for item in relation if isinstance(item, dict) and item.get("id")]


def _aggregate_period(date, label, expected_status, rows):
    if len(rows) != EXPECTED_DIRECTIONS:
        raise ValueError(
            f"Life Wheel period {label} must contain exactly {EXPECTED_DIRECTIONS} records; "
            f"found {len(rows)}."
        )

    direction_ids = []
    scores = []
    goal_scores = []
    goals = []
    ideals = []

    for row in rows:
        properties = row.get("properties") or {}
        ids = _direction_ids(properties)
        if len(ids) != 1:
            raise ValueError("Each Life Wheel record must relate to exactly one direction.")
        direction_ids.extend(ids)

        score = _number(properties, SCORE_PROPERTY)
        goal = _number(properties, GOAL_PROPERTY)
        ideal = _number(properties, IDEAL_PROPERTY)
        if not 0 <= score <= 10 or not 0 <= goal <= 10 or not 0 <= ideal <= 10:
            raise ValueError("Life Wheel scores, goals, and ideal values must be between 0 and 10.")
        scores.append(score)
        if goal > 0:
            goal_scores.append(score)
        goals.append(goal)
        ideals.append(ideal)

        actual_status = _status(properties)
        if expected_status == "draft" and actual_status != "Черновик":
            raise ValueError("The January 2027 Life Wheel period must contain draft records only.")
        if expected_status == "confirmed" and actual_status not in (None, "Подтверждена"):
            raise ValueError("A confirmed Life Wheel period contains a non-confirmed record.")

    if len(set(direction_ids)) != EXPECTED_DIRECTIONS:
        raise ValueError(f"Life Wheel period {label} contains duplicate or missing directions.")

    score_total = sum(scores)
    goal_score_total = sum(goal_scores)
    goal_total = sum(goal for goal in goals if goal > 0)
    ideal_total = sum(ideals)
    if ideal_total <= 0 or goal_total <= 0:
        raise ValueError(f"Life Wheel period {label} has an invalid aggregate denominator.")

    return {
        "date": date,
        "label": label,
        "status": expected_status,
        "score": round(score_total, 1),
        "goal_percent": round(goal_score_total / goal_total * 100, 1),
        "ideal_percent": round(score_total / ideal_total * 100, 1),
    }


def build_life_wheel_data(records):
    """Build the five agreed period aggregates from raw Notion records."""
    by_date = {}
    for record in records:
        date = _date(record.get("properties") or {})
        if date in {period[0] for period in PERIODS}:
            by_date.setdefault(date, []).append(record)

    periods = [
        _aggregate_period(date, label, status, by_date.get(date, []))
        for date, label, status in PERIODS
    ]
    return {
        "periods": periods,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }


def validate_public_life_wheel_data(data, records=None, secret_values=()):
    """Strict allowlist and source-leak checks before writing a public JSON feed."""
    def require(condition, message):
        if not condition:
            raise ValueError(f"Unsafe Life Wheel public data: {message}")

    require(isinstance(data, dict) and set(data) == PUBLIC_KEYS,
            "root keys differ from the public allowlist")
    require(isinstance(data["updated_at"], str), "updated_at must be a string")
    periods = data["periods"]
    require(isinstance(periods, list) and len(periods) == len(PERIODS),
            "exactly five aggregate periods are required")

    for item, (date, label, status) in zip(periods, PERIODS):
        require(isinstance(item, dict) and set(item) == PERIOD_KEYS,
                "period contains a non-aggregate or unexpected field")
        require(item["date"] == date and item["label"] == label and item["status"] == status,
                "period labels, order, or status do not match the approved periods")
        for key in ("score", "goal_percent", "ideal_percent"):
            value = item[key]
            require(type(value) in (int, float) and value >= 0,
                    f"{key} must be a non-negative number")
        require(item["score"] <= 200, "score exceeds the 0–200 scale")
        require(item["ideal_percent"] <= 100,
                "ideal percentage exceeds 100")

    serialized = json.dumps(data, ensure_ascii=False, sort_keys=True)
    require(not re.search(
        r"https?://|www\\.|notion\\.so/|\\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\\b|\\b[0-9a-f]{32}\\b",
        serialized,
        re.I,
    ), "contains a URL or page-like identifier")

    for secret in secret_values:
        if isinstance(secret, str) and secret:
            require(secret not in serialized, "contains a secret value")

    if records is not None:
        source_identifiers = set()
        for record in records:
            for key in ("id", "url"):
                value = record.get(key)
                if isinstance(value, str) and value:
                    source_identifiers.add(value)
            for direction in _direction_ids(record.get("properties") or {}):
                source_identifiers.add(direction)
        public_strings = {data["updated_at"]}
        for item in periods:
            public_strings.update((item["date"], item["label"], item["status"]))
        require(not (source_identifiers & public_strings),
                "contains a source page or direction identifier")

    return data
