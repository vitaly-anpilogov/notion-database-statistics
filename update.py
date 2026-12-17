
import os
import json
import time
import requests

from datetime import datetime, timezone


# ============================================================
# CONFIGURATION
# ============================================================

NOTION_TOKEN = os.getenv("NOTION_TOKEN")

WISHLIST_DATA_SOURCE_ID = os.getenv("WISHLIST_DATA_SOURCE_ID")
COUNTRIES_DATA_SOURCE_ID = os.getenv("COUNTRIES_DATA_SOURCE_ID")
BOOKS_DATA_SOURCE_ID = os.getenv("BOOKS_DATA_SOURCE_ID")

NOTION_VERSION = "2025-09-03"
NOTION_BASE_URL = "https://api.notion.com/v1"

HEADERS = {
    "Authorization": f"Bearer {NOTION_TOKEN}",
    "Notion-Version": NOTION_VERSION,
    "Content-Type": "application/json",
}


# ============================================================
# NOTION API
# ============================================================

def get_all_records(data_source_id):
    """Retrieve all records from a Notion data source."""

    if not data_source_id:
        raise ValueError("Missing Notion data source ID.")

    url = f"{NOTION_BASE_URL}/data_sources/{data_source_id}/query"

    records = []
    payload = {"page_size": 100}

    while True:
        response = None

        for attempt in range(5):
            try:
                response = requests.post(
                    url,
                    headers=HEADERS,
                    json=payload,
                    timeout=30,
                )

                if response.status_code == 429:
                    wait = int(response.headers.get("Retry-After", "2"))
                    print(f"Rate limited. Waiting {wait} seconds...")
                    time.sleep(wait)
                    continue

                if response.status_code >= 500:
                    time.sleep(2 ** attempt)
                    continue

                response.raise_for_status()
                break

            except requests.RequestException:
                if attempt == 4:
                    raise
                time.sleep(2 ** attempt)

        if response is None or not response.ok:
            raise RuntimeError(
                f"Notion API request failed: "
                f"{response.status_code if response else 'No response'}"
            )

        data = response.json()
        records.extend(data.get("results", []))

        if not data.get("has_more"):
            break

        payload["start_cursor"] = data.get("next_cursor")
        time.sleep(0.35)

    print(f"Retrieved {len(records)} records from {data_source_id}")
    return records


# ============================================================
# GENERAL HELPERS
# ============================================================

def number_value(prop):
    if not prop:
        return None

    value = prop.get("number")

    if value is None:
        return None

    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def date_value(prop):
    if not prop:
        return None

    date = prop.get("date")

    if not date:
        return None

    return date.get("start")


def rich_text_value(prop):
    if not prop:
        return ""

    items = prop.get("rich_text", [])
    return "".join(
        item.get("plain_text", "")
        for item in items
    )


def title_value(prop):
    if not prop:
        return ""

    items = prop.get("title", [])
    return "".join(
        item.get("plain_text", "")
        for item in items
    )


def cover_url(props):
    """Get a cover URL from Cover Image 1 or Cover Image."""

    external_url = props.get("Cover Image 1", {}).get("url")

    if external_url:
        return external_url

    files = props.get("Cover Image", {}).get("files", [])

    for file_item in files:
        file_data = file_item.get("file", {})
        external_data = file_item.get("external", {})

        url = file_data.get("url") or external_data.get("url")

        if url:
            return url

    return None


def write_json(path, data):
    """Write JSON and create missing directories."""

    directory = os.path.dirname(path)

    if directory:
        os.makedirs(directory, exist_ok=True)

    with open(path, "w", encoding="utf-8") as file:
        json.dump(
            data,
            file,
            ensure_ascii=False,
            indent=2,
        )

    print(f"Created: {path}")


# ============================================================
# STATUS STATISTICS
# ============================================================

def build_status_stats(records, property_name, property_type):
    """Build status counts, percentages and colors."""

    counts = {}
    colors = {}

    for record in records:
        props = record.get("properties", {})
        prop = props.get(property_name, {})

        value = prop.get(property_type)

        if not value:
            status_name = "Unknown"
            color = "gray"
        else:
            status_name = value.get("name", "Unknown")
            color = value.get("color", "gray")

        counts[status_name] = counts.get(status_name, 0) + 1
        colors[status_name] = color

    total = len(records)

    statuses = []

    for name, count in counts.items():
        statuses.append({
            "name": name,
            "count": count,
            "percent": round(count / total * 100, 1) if total else 0,
            "color": colors.get(name, "gray"),
        })

    return {
        "total": total,
        "status": counts,
        "statuses": statuses,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }


# ============================================================
# BOOK PUBLICATION TIMELINE
# ============================================================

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


# ============================================================
# BOOKS DASHBOARD
# ============================================================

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
    currently_reading = []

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

        # Currently reading
        if status_name == "Reading":

            formula = props.get("Progress %", {}).get("formula", {})
            progress = formula.get("number")

            author = rich_text_value(
                props.get("Author", {})
            )

            currently_reading.append({
                "title": title_value(
                    props.get("Title", {})
                ),
                "author": author,
                "progress": progress,
                "cover": cover_url(props),
            })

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
        "currently_reading": currently_reading,
        "genres": [],
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }


# ============================================================
# MAIN
# ============================================================

def main():

    if not NOTION_TOKEN:
        raise ValueError("Missing NOTION_TOKEN GitHub Secret.")

    required_sources = {
        "Wishlist": WISHLIST_DATA_SOURCE_ID,
        "Countries": COUNTRIES_DATA_SOURCE_ID,
        "Books": BOOKS_DATA_SOURCE_ID,
    }

    for name, source_id in required_sources.items():
        if not source_id:
            raise ValueError(
                f"Missing data source ID for {name}. "
                f"Check GitHub Variables and Secrets."
            )

    # --------------------------------------------------------
    # WISHLIST
    # --------------------------------------------------------

    print("\n=== WISHLIST ===")

    wishlist_records = get_all_records(
        WISHLIST_DATA_SOURCE_ID
    )

    wishlist_stats = build_status_stats(
        wishlist_records,
        "Status",
        "status",
    )

    write_json(
        "public/stats.json",
        wishlist_stats,
    )

    print(f"Records: {wishlist_stats['total']}")

    # --------------------------------------------------------
    # COUNTRIES
    # --------------------------------------------------------

    print("\n=== COUNTRIES ===")

    countries_records = get_all_records(
        COUNTRIES_DATA_SOURCE_ID
    )

    countries_stats = build_status_stats(
        countries_records,
        "Travel status",
        "select",
    )

    write_json(
        "public/countries/stats.json",
        countries_stats,
    )

    print(f"Records: {countries_stats['total']}")

    # --------------------------------------------------------
    # BOOKS
    # --------------------------------------------------------

    print("\n=== BOOKS ===")

    books_records = get_all_records(
        BOOKS_DATA_SOURCE_ID
    )

    books_data = build_books_data(
        books_records
    )

    write_json(
        "public/books/books-data.json",
        books_data,
    )

    print(f"Records: {books_data['total']}")
    print("Book statuses:", json.dumps(
        books_data["status"],
        ensure_ascii=False,
    ))
    print("Metrics:", json.dumps(
        books_data["metrics"],
        ensure_ascii=False,
    ))

    print("\nAll dashboards updated successfully.")


if __name__ == "__main__":
    main()
