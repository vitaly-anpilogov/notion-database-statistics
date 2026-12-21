"""Private, encrypted detailed feed for the Life Wheel radar."""
import base64
import json
import os
from datetime import datetime, timezone

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from notion_stats.adapters.life_wheel import (
    EXPECTED_DIRECTIONS, SCORE_PROPERTY, GOAL_PROPERTY, DATE_PROPERTY,
    RELATION_PROPERTY, STATUS_PROPERTY,
)

PERIODS = (
    ("2024-01-01", None),
    ("2025-07-16", None),
    ("2026-01-01", "Подтверждена"),
    ("2026-07-01", "Подтверждена"),
    ("2027-01-01", "Черновик"),
)

# Category assignment is part of the agreed Life Wheel taxonomy.
CATEGORIES = {
    "Состояние здоровья": "Физиология",
    "Спорт": "Физиология",
    "Стресс": "Физиология",
    "Отдых": "Физиология",
    "Деньги на 5 лет": "Безопасность и комфорт",
    "Жильё в безопасности": "Безопасность и комфорт",
    "Пассивный доход": "Безопасность и комфорт",
    "Защита жизни": "Безопасность и комфорт",
    "Семья": "Социализация",
    "Мама": "Социализация",
    "Друзья": "Социализация",
    "Работа": "Социализация",
    "Карьера": "Самоуважение и признание",
    "Создание ценности": "Самоуважение и признание",
    "Научная работа": "Самоуважение и признание",
    "Общественная работа": "Самоуважение и признание",
    "Изучение языков": "Духовное развитие",
    "Профессиональное развитие": "Духовное развитие",
    "Духовное развитие": "Духовное развитие",
    "Творческое развитие": "Духовное развитие",
}

def _title(record):
    for prop in (record.get("properties") or {}).values():
        if prop.get("type") == "title" or "title" in prop:
            return "".join(x.get("plain_text", "") for x in (prop.get("title") or []))
    return ""

def build_life_wheel_analysis_data(rating_records, direction_records):
    names = {r.get("id"): _title(r) for r in direction_records}
    if len(names) != EXPECTED_DIRECTIONS or any(not name for name in names.values()):
        raise ValueError("Life Wheel direction reference must contain 20 named directions.")
    if set(names.values()) != set(CATEGORIES):
        raise ValueError("Life Wheel direction names do not match the approved category map.")
    periods = []
    for period_date, required_status in PERIODS:
        rows = []
        for record in rating_records:
            props = record.get("properties") or {}
            value = ((props.get(DATE_PROPERTY) or {}).get("date") or {}).get("start")
            if not isinstance(value, str) or value[:10] != period_date:
                continue
            status = ((props.get(STATUS_PROPERTY) or {}).get("select") or {}).get("name")
            if required_status and status != required_status:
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
            name = names[direction_id]
            rows.append({"name": name, "category": CATEGORIES[name], "score": score, "goal": goal})
        if len(rows) != EXPECTED_DIRECTIONS or len({r["name"] for r in rows}) != EXPECTED_DIRECTIONS:
            raise ValueError(f"Life Wheel period {period_date} must contain 20 unique directions.")
        periods.append({"date": period_date, "directions": sorted(rows, key=lambda x: list(CATEGORIES).index(x["name"]))})
    return {"periods": periods, "updated_at": datetime.now(timezone.utc).isoformat()}

def encrypt_life_wheel_data(data, key_text):
    """AES-256-GCM envelope. The key is a base64-encoded 32-byte value."""
    if not isinstance(key_text, str) or not key_text.strip():
        raise ValueError("Missing LIFE_WHEEL_ENCRYPTION_KEY GitHub Secret.")
    try:
        key = base64.b64decode(key_text.strip(), validate=True)
    except Exception as exc:
        raise ValueError("LIFE_WHEEL_ENCRYPTION_KEY must be valid standard Base64.") from exc
    if len(key) != 32:
        raise ValueError("LIFE_WHEEL_ENCRYPTION_KEY must decode to exactly 32 bytes.")
    nonce = os.urandom(12)
    plaintext = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ciphertext = AESGCM(key).encrypt(nonce, plaintext, None)
    return {
        "v": 1,
        "alg": "A256GCM",
        "nonce": base64.b64encode(nonce).decode("ascii"),
        "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
    }
