from datetime import datetime, timezone

from notion_stats.client import (
    cover_url,
    date_value,
    number_value,
    rich_text_value,
    title_value,
)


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
