"""Generic sequential pipeline for configured Notion databases."""
import os
from notion_stats.adapters.books import build_books_data, validate_public_books_data
from notion_stats.adapters.life_wheel import build_life_wheel_data, validate_public_life_wheel_data
from notion_stats.adapters.life_wheel_analysis import build_life_wheel_analysis_data, encrypt_life_wheel_data
from notion_stats.adapters.status_summary import build_status_stats
from notion_stats.config import DATABASES
from notion_stats.output import write_json

ADAPTERS = {"status_summary": build_status_stats, "books": build_books_data, "life_wheel": build_life_wheel_data}

def run_pipeline(notion_client, databases=DATABASES, adapters=ADAPTERS, environ=None, writer=write_json):
    """Fetch, adapt, validate, and write each configured database in order."""
    environment = os.environ if environ is None else environ
    data_source_ids = {}
    for internal_name, config in databases.items():
        data_source_id = environment.get(config.data_source_id_env)
        if not data_source_id:
            raise ValueError(f"Missing data source ID for {config.name}. Check GitHub Variables and Secrets.")
        if config.adapter_id not in adapters:
            raise ValueError(f"Unknown adapter '{config.adapter_id}' configured for {config.name}.")
        data_source_ids[internal_name] = data_source_id
    direction_source_id = environment.get("LIFE_WHEEL_DIRECTIONS_DATA_SOURCE_ID")
    if "life_wheel" in databases and not direction_source_id:
        raise ValueError("Missing data source ID for Life Wheel directions. Check GitHub Variables.")
    encryption_key = environment.get("LIFE_WHEEL_ENCRYPTION_KEY")
    if "life_wheel" in databases and not encryption_key:
        raise ValueError("Missing LIFE_WHEEL_ENCRYPTION_KEY GitHub Secret; refusing to publish detailed Life Wheel data.")
    for internal_name, config in databases.items():
        print(f"\\n=== {config.name.upper()} ===")
        records = notion_client.get_all_records(data_source_ids[internal_name])
        result = adapters[config.adapter_id](records, **dict(config.adapter_options))
        secret_values = tuple(value for key, value in environment.items()
            if any(marker in key.casefold() for marker in ("token", "secret", "password", "credential", "private_key"))
            and isinstance(value, str) and value)
        if internal_name == "books":
            validate_public_books_data(result, records, secret_values)
        elif internal_name == "life_wheel":
            validate_public_life_wheel_data(result, records, secret_values)
        writer(config.output_json_path, result)
        if internal_name == "life_wheel":
            direction_records = notion_client.get_all_records(direction_source_id)
            if not records or not direction_records:
                raise ValueError("Life Wheel ratings or directions are empty; refusing to publish an incomplete radar feed.")
            detailed = build_life_wheel_analysis_data(records, direction_records)
            encrypted = encrypt_life_wheel_data(detailed, encryption_key)
            writer("public/life-wheel/radar-data.enc.json", encrypted)
            print(f"Direction records: {len(direction_records)}")
        print(f"Records: {len(records)}")
