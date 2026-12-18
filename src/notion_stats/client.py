import time

import requests


NOTION_VERSION = "2025-09-03"
NOTION_BASE_URL = "https://api.notion.com/v1"


class NotionClient:
    """Client for querying Notion data sources with pagination and retries."""

    def __init__(self, token):
        self.base_url = NOTION_BASE_URL
        self.last_page_count = 0
        self.headers = {
            "Authorization": f"Bearer {token}",
            "Notion-Version": NOTION_VERSION,
            "Content-Type": "application/json",
        }

    def _request(self, method, path, *, json_body=None):
        """Make a Notion request with bounded retries and quiet failures."""
        url = f"{self.base_url}{path}"
        for attempt in range(5):
            try:
                response = requests.request(
                    method, url, headers=self.headers, json=json_body, timeout=30
                )
            except requests.RequestException:
                if attempt == 4:
                    raise RuntimeError("Notion request failed after retries.") from None
                time.sleep(2 ** attempt)
                continue
            if response.status_code == 429 or response.status_code >= 500:
                if attempt == 4:
                    response.raise_for_status()
                wait = int(response.headers.get("Retry-After", "2")) if response.status_code == 429 else 2 ** attempt
                time.sleep(wait)
                continue
            response.raise_for_status()
            return response.json()
        raise RuntimeError("Notion request failed after retries.")

    def get_data_source(self, data_source_id):
        if not data_source_id:
            raise ValueError("Missing Notion data source ID.")
        return self._request("GET", f"/data_sources/{data_source_id}")

    def get_database(self, database_id):
        if not database_id:
            raise ValueError("Missing Notion database ID.")
        return self._request("GET", f"/databases/{database_id}")

    def update_data_source(self, data_source_id, properties):
        if not data_source_id:
            raise ValueError("Missing Notion data source ID.")
        return self._request("PATCH", f"/data_sources/{data_source_id}", json_body={"properties": properties})

    def update_page_properties(self, page_id, properties):
        if not page_id:
            raise ValueError("Missing Notion page ID.")
        return self._request("PATCH", f"/pages/{page_id}", json_body={"properties": properties})

    def get_page(self, page_id):
        if not page_id:
            raise ValueError("Missing Notion page ID.")
        return self._request("GET", f"/pages/{page_id}")

    def get_all_records(self, data_source_id):
        """Retrieve all records from a Notion data source."""

        if not data_source_id:
            raise ValueError("Missing Notion data source ID.")

        url = f"{self.base_url}/data_sources/{data_source_id}/query"

        records = []
        self.last_page_count = 0
        seen_cursors = set()
        payload = {"page_size": 100}

        while True:
            response = None

            for attempt in range(5):
                try:
                    response = requests.post(
                        url,
                        headers=self.headers,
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
            self.last_page_count += 1
            records.extend(data.get("results", []))

            if not data.get("has_more"):
                break

            next_cursor = data.get("next_cursor")
            if not next_cursor or next_cursor in seen_cursors:
                raise RuntimeError("Notion pagination returned an invalid cursor.")
            seen_cursors.add(next_cursor)
            payload["start_cursor"] = next_cursor
            time.sleep(0.35)

        print(f"Retrieved {len(records)} Notion records across {self.last_page_count} query pages.")
        return records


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
