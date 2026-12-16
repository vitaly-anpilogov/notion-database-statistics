def build_books_data(records):
    total = len(records)
    status_counts = {"To Read": 0, "Reading": 0, "Completed": 0}
    page_values = []
    published_values = []
    finish_dates = 0
    currently_reading = []

    for record in records:
        props = record.get("properties", {})

        status = props.get("Status", {}).get("status")
        status_name = status.get("name") if status else "Unknown"
        status_counts[status_name] = status_counts.get(status_name, 0) + 1

        total_pages = number_value(props.get("Total Pages", {}))
        if total_pages is not None and total_pages > 0:
            page_values.append(total_pages)

        published = number_value(props.get("Published", {}))
        if published is not None:
            published_values.append(int(published))

        if date_value(props.get("Date Finished", {})):
            finish_dates += 1

        if status_name == "Reading":
            formula = props.get("Progress %", {}).get("formula", {})
            progress = formula.get("number")
            author = rich_text_value(props.get("Author", {}))
            currently_reading.append({
                "title": title_value(props.get("Title", {})),
                "author": author,
                "progress": progress,
                "cover": cover_url(props),
            })

    page_count = len(page_values)
    total_pages_sum = sum(page_values)
    metrics = {
        "total_pages": int(total_pages_sum),
        "books_with_pages": page_count,
        "average_pages": round(total_pages_sum / page_count, 2) if page_count else 0,
        "longest_book": int(max(page_values)) if page_values else 0,
        "books_with_finish_date": finish_dates,
    }

    length_ranges = [
        ("≤ 100", 1, 100),
        ("101–200", 101, 200),
        ("201–300", 201, 300),
        ("301–500", 301, 500),
        ("> 500", 501, float("inf")),
    ]
    length_distribution = []
    for label, low, high in length_ranges:
        count = sum(1 for value in page_values if low <= value <= high)
        length_distribution.append({"label": label, "count": count})

    publication_counts = {}
    for year in published_values:
        bucket = publication_bucket(year)
        publication_counts[bucket] = publication_counts.get(bucket, 0) + 1

    publication_order = [
        "Before 1800", "1801–1850", "1851–1900", "1901–1950",
        "1951–2000", "2001–2010", "2011–2020", "2021–2024+"
    ]
    publication_timeline = [
        {"label": label, "count": publication_counts.get(label, 0)}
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


def main():
    # Wishlist: preserve the existing dashboard output and property.
    wishlist_records = get_all_records(WISHLIST_DATA_SOURCE_ID)
    wishlist_stats = build_status_stats(wishlist_records, "Status", "status")
    write_json("public/stats.json", wishlist_stats)

    # Countries: use the new Travel status Select property.
    countries_records = get_all_records(COUNTRIES_DATA_SOURCE_ID)
    countries_stats = build_status_stats(countries_records, "Travel status", "select")
    write_json("public/countries/stats.json", countries_stats)

    # Books: generate a shared data feed for all modular HTML blocks.
    books_records = get_all_records(BOOKS_DATA_SOURCE_ID)
    books_data = build_books_data(books_records)
    write_json("public/books/books-data.json", books_data)

    print("=== WISHLIST ===")
    print(f"Records: {wishlist_stats['total']}")
    print("=== COUNTRIES ===")
    print(f"Records: {countries_stats['total']}")
    print("=== BOOKS ===")
    print(json.dumps(books_data, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
