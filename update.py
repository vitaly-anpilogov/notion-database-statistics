
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "src")))

from notion_stats.client import NotionClient
from notion_stats.adapters.books import build_books_data, publication_bucket
from notion_stats.adapters.status_summary import build_status_stats
from notion_stats.output import write_json
from notion_stats.pipeline import run_pipeline


# ============================================================
# CONFIGURATION
# ============================================================

NOTION_TOKEN = os.getenv("NOTION_TOKEN")

NOTION_CLIENT = NotionClient(NOTION_TOKEN)

# ============================================================
# MAIN
# ============================================================

def main():

    if not NOTION_TOKEN:
        raise ValueError("Missing NOTION_TOKEN GitHub Secret.")

    run_pipeline(NOTION_CLIENT, writer=write_json)

    print("\nAll dashboards updated successfully.")


if __name__ == "__main__":
    main()
