"""JSON output helpers for dashboard data."""

import json
import os


def write_json(path, data):
    """Write JSON using the dashboard's existing serialization format."""

    # Serialize before opening the destination so invalid data cannot truncate
    # an existing dashboard feed.
    serialized = json.dumps(data, ensure_ascii=False, indent=2)
    directory = os.path.dirname(path)

    try:
        if directory:
            os.makedirs(directory, exist_ok=True)

        with open(path, "w", encoding="utf-8") as file:
            file.write(serialized)
    except OSError as error:
        raise OSError(f"Failed to write JSON to {path}: {error}") from error

    print(f"Created: {path}")
