
import os
import sys
import json

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "src")))

from notion_stats.client import NotionClient
from notion_stats.adapters.books import build_books_data, publication_bucket
from notion_stats.adapters.status_summary import build_status_stats
from notion_stats.config import DATABASES


# ============================================================
# CONFIGURATION
# ============================================================

NOTION_TOKEN = os.getenv("NOTION_TOKEN")

WISHLIST_CONFIG = DATABASES["wishlist"]
COUNTRIES_CONFIG = DATABASES["countries"]
BOOKS_CONFIG = DATABASES["books"]

WISHLIST_DATA_SOURCE_ID = os.getenv(WISHLIST_CONFIG.data_source_id_env)
COUNTRIES_DATA_SOURCE_ID = os.getenv(COUNTRIES_CONFIG.data_source_id_env)
BOOKS_DATA_SOURCE_ID = os.getenv(BOOKS_CONFIG.data_source_id_env)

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
# MAIN
# ============================================================

def main():

    if not NOTION_TOKEN:
        raise ValueError("Missing NOTION_TOKEN GitHub Secret.")

    required_sources = {
        WISHLIST_CONFIG.name: WISHLIST_DATA_SOURCE_ID,
        COUNTRIES_CONFIG.name: COUNTRIES_DATA_SOURCE_ID,
        BOOKS_CONFIG.name: BOOKS_DATA_SOURCE_ID,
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
        WISHLIST_CONFIG.adapter_options["property_name"],
        WISHLIST_CONFIG.adapter_options["property_type"],
    )

    write_json(
        WISHLIST_CONFIG.output_json_path,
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
        COUNTRIES_CONFIG.adapter_options["property_name"],
        COUNTRIES_CONFIG.adapter_options["property_type"],
    )

    write_json(
        COUNTRIES_CONFIG.output_json_path,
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
        BOOKS_CONFIG.output_json_path,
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
