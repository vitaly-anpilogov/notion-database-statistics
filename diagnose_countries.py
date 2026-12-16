
import os
import json
import requests
from collections import Counter, defaultdict
from datetime import datetime, timezone

NOTION_TOKEN = os.environ["NOTION_TOKEN"]
DATA_SOURCE_ID = os.environ["COUNTRIES_DATA_SOURCE_ID"]
NOTION_VERSION = "2025-09-03"

HEADERS = {
    "Authorization": f"Bearer {NOTION_TOKEN}",
    "Notion-Version": NOTION_VERSION,
    "Content-Type": "application/json",
}

BASE_URL = "https://api.notion.com/v1"


def notion_get(url):
    response = requests.get(url, headers=HEADERS)
    response.raise_for_status()
    return response.json()


def notion_post(url, payload):
    response = requests.post(url, headers=HEADERS, json=payload)
    response.raise_for_status()
    return response.json()


def extract_value(prop):
    """Return a readable value from common Notion property types."""
    if not prop:
        return None

    prop_type = prop.get("type")

    if prop_type == "checkbox":
        return prop.get("checkbox")

    if prop_type in ("status", "select"):
        item = prop.get(prop_type)
        return item.get("name") if item else None

    if prop_type in ("title", "rich_text"):
        items = prop.get(prop_type, [])
        return "".join(item.get("plain_text", "") for item in items) or None

    if prop_type == "multi_select":
        return [item.get("name") for item in prop.get("multi_select", [])]

    if prop_type == "number":
        return prop.get("number")

    if prop_type == "url":
        return prop.get("url")

    if prop_type == "date":
        item = prop.get("date")
        return item.get("start") if item else None

    return f"[unsupported: {prop_type}]"


def normalize_bool(value):
    """Normalize common checkbox/select representations."""
    if value is True:
        return "Да"
    if value is False:
        return "Нет"
    if value is None:
        return "Пусто"

    text = str(value).strip().lower()

    if text in ("да", "yes", "true", "1"):
        return "Да"
    if text in ("нет", "no", "false", "0"):
        return "Нет"
    if text == "":
        return "Пусто"

    return f"Другое: {value}"


def main():
    print("Получаем структуру Data Source...")
    source = notion_get(f"{BASE_URL}/data_sources/{DATA_SOURCE_ID}")

    properties = source.get("properties", {})

    print("\n=== СТРУКТУРА БАЗЫ ===")
    for name, definition in properties.items():
        print(f"- {name}: {definition.get('type')}")

    # Find the country title property automatically.
    title_property = next(
        (name for name, definition in properties.items()
         if definition.get("type") == "title"),
        None
    )

    if not title_property:
        raise ValueError("Не удалось найти title property в базе.")

    required_fields = ["Visited", "Bucket list"]
    for field in required_fields:
        if field not in properties:
            raise ValueError(f"Не найдено поле '{field}' в базе.")

    print(f"\nПоле названия страны: {title_property}")
    print(f"Visited: {properties['Visited']['type']}")
    print(f"Bucket list: {properties['Bucket list']['type']}")

    print("\nПолучаем все записи...")
    records = []
    cursor = None

    while True:
        payload = {"page_size": 100}
        if cursor:
            payload["start_cursor"] = cursor

        result = notion_post(
            f"{BASE_URL}/data_sources/{DATA_SOURCE_ID}/query",
            payload
        )

        records.extend(result.get("results", []))

        if not result.get("has_more"):
            break

        cursor = result.get("next_cursor")

    print(f"Всего записей: {len(records)}")

    combinations = Counter()
    examples = defaultdict(list)
    raw_values = {
        "Visited": Counter(),
        "Bucket list": Counter(),
    }

    for page in records:
        props = page.get("properties", {})

        country = extract_value(props.get(title_property)) or "(без названия)"

        visited_raw = extract_value(props.get("Visited"))
        bucket_raw = extract_value(props.get("Bucket list"))

        raw_values["Visited"][str(visited_raw)] += 1
        raw_values["Bucket list"][str(bucket_raw)] += 1

        visited = normalize_bool(visited_raw)
        bucket = normalize_bool(bucket_raw)

        combination = (visited, bucket)
        combinations[combination] += 1

        if len(examples[combination]) < 100:
            examples[combination].append(country)

    print("\n=== ЗНАЧЕНИЯ ПОЛЕЙ ===")
    for field, counter in raw_values.items():
        print(f"\n{field}:")
        for value, count in counter.items():
            print(f"  {value}: {count}")

    print("\n=== ВСЕ КОМБИНАЦИИ ===")
    for combination, count in combinations.most_common():
        print(f"\nVisited={combination[0]} | Bucket list={combination[1]}: {count}")
        for country in examples[combination]:
            print(f"  - {country}")

    errors = examples.get(("Да", "Нет"), [])

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "data_source_id": DATA_SOURCE_ID,
        "total": len(records),
        "title_property": title_property,
        "properties": {
            name: definition.get("type")
            for name, definition in properties.items()
        },
        "raw_values": {
            field: dict(counter)
            for field, counter in raw_values.items()
        },
        "combinations": [
            {
                "visited": combination[0],
                "bucket_list": combination[1],
                "count": count,
                "countries": examples[combination],
            }
            for combination, count in combinations.items()
        ],
        "errors": errors,
    }

    with open("countries_diagnostic.json", "w", encoding="utf-8") as file:
        json.dump(report, file, ensure_ascii=False, indent=2)

    print("\n=== ИТОГ ===")
    print(f"Total: {len(records)}")
    print(f"Ошибочных записей (Да / Нет): {len(errors)}")
    print("Отчёт сохранён в countries_diagnostic.json")


if __name__ == "__main__":
    main()
