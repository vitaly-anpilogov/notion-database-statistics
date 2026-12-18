from datetime import datetime, timezone

from notion_stats.client import (
    date_value,
    number_value,
)


BOOKS_PUBLIC_KEYS = frozenset({
    "total",
    "status",
    "metrics",
    "length_distribution",
    "publication_timeline",
    "genres",
    "genre_configured",
    "meta_genres",
    "meta_genre_configured",
    "updated_at",
})
BOOKS_METRIC_KEYS = frozenset({
    "total_pages",
    "books_with_pages",
    "average_pages",
    "longest_book",
    "books_with_finish_date",
})
_SAFE_SOURCE_PROPERTIES = {
    "status", "genre", "metagenre", "genrereview", "metagenrereview",
    "totalpages", "published", "datefinished",
}
_PUBLIC_DIMENSION_PROPERTIES = {
    "status", "genre", "metagenre", "genrereview", "metagenrereview",
}


def publication_bucket(year):

    if year <= 1800:
        return "Before 1800"
    elif year <= 1850:
        return "1801–1850"
    elif year <= 1900:
        return "1851–1900"
    elif year <= 1950:
        return "1901–1950"
    elif year <= 2000:
        return "1951–2000"
    elif year <= 2010:
        return "2001–2010"
    elif year <= 2020:
        return "2011–2020"
    else:
        return "2021–2024+"


def _property_texts(value):
    """Collect human-readable strings from a source property for leak checks."""
    if isinstance(value, str):
        return [value] if value else []
    if isinstance(value, list):
        return [text for item in value for text in _property_texts(item)]
    if isinstance(value, dict):
        texts = []
        for key, item in value.items():
            if key not in {"id", "type", "color"}:
                texts.extend(_property_texts(item))
        return texts
    return []


def _genre_counts(records):
    counts = {}
    for record in records:
        prop = record.get("properties", {}).get("Genre", {})
        if prop.get("type") == "multi_select":
            selected = prop.get("multi_select") or []
            names = [item.get("name", "") for item in selected]
        elif prop.get("type") == "select":
            selected = prop.get("select") or {}
            names = [selected.get("name", "")]
        else:
            # Do not infer genres from free-text properties such as Why to Read.
            continue
        for name in names:
            if name:
                counts[name] = counts.get(name, 0) + 1
    return [
        {"name": name, "count": count}
        for name, count in sorted(counts.items(), key=lambda item: (-item[1], item[0].casefold()))
    ]


def _has_genre_property(records):
    return any(
        record.get("properties", {}).get("Genre", {}).get("type") in ("select", "multi_select")
        for record in records
    )


def _meta_genre_counts(records, total):
    """Count each selected Meta-genre and its share of the full library."""
    counts = {}
    for record in records:
        prop = record.get("properties", {}).get("Meta-genre", {})
        if prop.get("type") != "select":
            continue
        selected = prop.get("select") or {}
        name = selected.get("name") if isinstance(selected, dict) else None
        if name:
            counts[name] = counts.get(name, 0) + 1
    return [
        {
            "name": name,
            "count": count,
            "percent": round(count / total * 100, 1) if total else 0.0,
        }
        for name, count in sorted(counts.items(), key=lambda item: (-item[1], item[0].casefold()))
    ]


def _has_meta_genre_property(records):
    return any(
        record.get("properties", {}).get("Meta-genre", {}).get("type") == "select"
        for record in records
    )


def validate_public_books_data(data, records=None, secret_values=()):
    """Enforce an aggregate-only Books feed schema and reject source leaks."""
    import json
    import re

    def require(condition, message):
        if not condition:
            raise ValueError(f"Unsafe Books public data: {message}")

    require(isinstance(data, dict) and set(data) == BOOKS_PUBLIC_KEYS,
            "root keys differ from the public allowlist")
    require(type(data["total"]) is int and data["total"] >= 0,
            "total must be a non-negative integer")
    require(isinstance(data["status"], dict), "status must be an aggregate object")
    require(all(isinstance(name, str) and name and type(count) is int and count >= 0
                for name, count in data["status"].items()),
            "status contains a non-aggregate value")
    require(isinstance(data["metrics"], dict) and set(data["metrics"]) == BOOKS_METRIC_KEYS,
            "metrics keys differ from the allowlist")
    for key, value in data["metrics"].items():
        require(type(value) in (int, float) and value >= 0,
                f"metric {key!r} must be a non-negative number")
    require(isinstance(data["updated_at"], str), "updated_at must be a string")

    for key in ("length_distribution", "publication_timeline"):
        value = data[key]
        require(isinstance(value, list), f"{key} must be an aggregate list")
        require(all(isinstance(item, dict) and set(item) == {"label", "count"}
                    and isinstance(item["label"], str) and type(item["count"]) is int
                    and item["count"] >= 0 for item in value),
                f"{key} contains non-aggregate entries")
    require(isinstance(data["genres"], list), "genres must be an aggregate list")
    require(all(isinstance(item, dict) and set(item) == {"name", "count"}
                and isinstance(item["name"], str) and type(item["count"]) is int
                and item["count"] >= 0 for item in data["genres"]),
            "genres contains non-aggregate entries")
    require(type(data["genre_configured"]) is bool,
            "genre_configured must be a boolean")
    require(isinstance(data["meta_genres"], list), "meta_genres must be an aggregate list")
    require(all(
        isinstance(item, dict) and set(item) == {"name", "count", "percent"}
        and isinstance(item["name"], str) and item["name"]
        and type(item["count"]) is int and 0 <= item["count"] <= data["total"]
        and type(item["percent"]) is float and 0 <= item["percent"] <= 100
        and item["percent"] == (round(item["count"] / data["total"] * 100, 1) if data["total"] else 0.0)
        for item in data["meta_genres"]
    ), "meta_genres contains invalid counts or percentages")
    require(type(data["meta_genre_configured"]) is bool,
            "meta_genre_configured must be a boolean")
    require(sum(data["status"].values()) == data["total"],
            "status counts do not sum to total")
    has_source_records = records is not None
    source_records = records if records is not None else ()
    if has_source_records:
        require(data["total"] == len(source_records),
                "total does not match the number of source pages")

    serialized = json.dumps(data, ensure_ascii=False, sort_keys=True)
    require(not re.search(
        r"https?://|www\.|notion\.so/|amazonaws\.com/|X-Amz-|AWSAccessKeyId=|Signature=|[?&](?:token|sig)=",
        serialized,
        re.I,
    ),
            "contains a URL or signed URL")
    require(not re.search(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b|\b[0-9a-f]{32}\b", serialized, re.I),
            "contains a page-like identifier")
    require(not re.search(r"\b(?:ntn|secret)_[A-Za-z0-9_-]{12,}|\bgh[pousr]_[A-Za-z0-9_]{20,}|\bAKIA[0-9A-Z]{16}\b", serialized),
            "contains a recognizable credential")

    forbidden_values = {value for value in secret_values if isinstance(value, str) and value}
    forbidden_exact_values = set()
    allowed_dimension_values = set()
    for record in source_records:
        for key in ("id", "url"):
            value = record.get(key)
            if isinstance(value, str) and value:
                forbidden_exact_values.add(value)
        for name, prop in record.get("properties", {}).items():
            normalized = "".join(char for char in name.casefold() if char.isalnum())
            if normalized in _PUBLIC_DIMENSION_PROPERTIES:
                allowed_dimension_values.update(_property_texts(prop))
            if normalized in _SAFE_SOURCE_PROPERTIES:
                continue
            texts = _property_texts(prop)
            # No non-aggregate property text may be republished as a label.
            forbidden_exact_values.update(texts)
    # A book title/author can coincidentally equal an allowed category such as
    # "History". The dashboard emits that string only from the dedicated
    # dimension properties, so the duplicate occurrence is not a record leak.
    forbidden_exact_values.difference_update(allowed_dimension_values)
    public_strings = set()

    def collect_strings(value):
        if isinstance(value, str):
            public_strings.add(value)
        elif isinstance(value, dict):
            for key, item in value.items():
                public_strings.add(key)
                collect_strings(item)
        elif isinstance(value, list):
            for item in value:
                collect_strings(item)

    collect_strings(data)
    require(not (forbidden_exact_values & public_strings),
            "contains source record text or page identifier")
    for value in forbidden_values:
        if value in serialized:
            require(False, "contains a secret value")
    return data


def build_books_data(records):

    total = len(records)

    status_counts = {
        "To Read": 0,
        "Reading": 0,
        "Completed": 0,
    }

    page_values = []
    published_values = []
    finish_dates = 0

    for record in records:

        props = record.get("properties", {})

        # Status
        status = props.get("Status", {}).get("status")
        status_name = status.get("name") if status else "Unknown"

        status_counts[status_name] = (
            status_counts.get(status_name, 0) + 1
        )

        # Total pages
        total_pages = number_value(
            props.get("Total Pages", {})
        )

        if total_pages is not None and total_pages > 0:
            page_values.append(total_pages)

        # Publication year
        published = number_value(
            props.get("Published", {})
        )

        if published is not None:
            published_values.append(int(published))

        # Finished books
        if date_value(props.get("Date Finished", {})):
            finish_dates += 1

    # --------------------------------------------------------
    # Reading metrics
    # --------------------------------------------------------

    page_count = len(page_values)
    total_pages_sum = sum(page_values)

    metrics = {
        "total_pages": int(total_pages_sum),
        "books_with_pages": page_count,
        "average_pages": (
            round(total_pages_sum / page_count, 2)
            if page_count else 0
        ),
        "longest_book": (
            int(max(page_values))
            if page_values else 0
        ),
        "books_with_finish_date": finish_dates,
    }

    # --------------------------------------------------------
    # Book length distribution
    # --------------------------------------------------------

    length_ranges = [
        ("≤ 100", 1, 100),
        ("101–200", 101, 200),
        ("201–300", 201, 300),
        ("301–500", 301, 500),
        ("> 500", 501, float("inf")),
    ]

    length_distribution = []

    for label, low, high in length_ranges:

        count = sum(
            1 for value in page_values
            if low <= value <= high
        )

        length_distribution.append({
            "label": label,
            "count": count,
        })

    # --------------------------------------------------------
    # Publication timeline
    # --------------------------------------------------------

    publication_counts = {}

    for year in published_values:

        bucket = publication_bucket(year)

        publication_counts[bucket] = (
            publication_counts.get(bucket, 0) + 1
        )

    publication_order = [
        "Before 1800",
        "1801–1850",
        "1851–1900",
        "1901–1950",
        "1951–2000",
        "2001–2010",
        "2011–2020",
        "2021–2024+",
    ]

    publication_timeline = [
        {
            "label": label,
            "count": publication_counts.get(label, 0),
        }
        for label in publication_order
        if publication_counts.get(label, 0)
    ]

    return {
        "total": total,
        "status": status_counts,
        "metrics": metrics,
        "length_distribution": length_distribution,
        "publication_timeline": publication_timeline,
        "genres": _genre_counts(records),
        "genre_configured": _has_genre_property(records),
        "meta_genres": _meta_genre_counts(records, total),
        "meta_genre_configured": _has_meta_genre_property(records),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
