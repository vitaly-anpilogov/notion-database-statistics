
import os
import sys
import json

from datetime import datetime, timezone

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "src")))

from notion_stats.client import (
    NotionClient,
    cover_url,
    date_value,
    number_value,
    rich_text_value,
    title_value,
)


# ============================================================
# CONFIGURATION
# ============================================================

NOTION_TOKEN = os.getenv("NOTION_TOKEN")

WISHLIST_DATA_SOURCE_ID = os.getenv("WISHLIST_DATA_SOURCE_ID")
COUNTRIES_DATA_SOURCE_ID = os.getenv("COUNTRIES_DATA_SOURCE_ID")
BOOKS_DATA_SOURCE_ID = os.getenv("BOOKS_DATA_SOURCE_ID")

NOTION_CLIENT = NotionClient(NOTION_TOKEN)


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

    wishlist_records = NOTION_CLIENT.get_all_records(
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

    countries_records = NOTION_CLIENT.get_all_records(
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

    books_records = NOTION_CLIENT.get_all_records(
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
