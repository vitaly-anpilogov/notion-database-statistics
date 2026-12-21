"""Configuration for Notion databases consumed by the update command."""

from dataclasses import dataclass, field
from typing import Mapping


@dataclass(frozen=True)
class DatabaseConfig:
    """Static settings for one database; credentials and IDs stay external."""

    internal_name: str
    name: str
    data_source_id_env: str
    output_json_path: str
    adapter_id: str
    adapter_options: Mapping[str, str] = field(default_factory=dict)


DATABASES = {
    "wishlist": DatabaseConfig(
        internal_name="wishlist",
        name="Wishlist",
        data_source_id_env="WISHLIST_DATA_SOURCE_ID",
        output_json_path="public/stats.json",
        adapter_id="status_summary",
        adapter_options={"property_name": "Status", "property_type": "status"},
    ),
    "countries": DatabaseConfig(
        internal_name="countries",
        name="Countries",
        data_source_id_env="COUNTRIES_DATA_SOURCE_ID",
        output_json_path="public/countries/stats.json",
        adapter_id="status_summary",
        adapter_options={"property_name": "Travel status", "property_type": "select"},
    ),
    "books": DatabaseConfig(
        internal_name="books",
        name="Books",
        data_source_id_env="BOOKS_DATA_SOURCE_ID",
        output_json_path="public/books/books-data.json",
        adapter_id="books",
    ),
    "life_wheel": DatabaseConfig(
        internal_name="life_wheel",
        name="Life Wheel",
        data_source_id_env="LIFE_WHEEL_DATA_SOURCE_ID",
        output_json_path="public/life-wheel/life-wheel-data.json",
        adapter_id="life_wheel",
    ),
}
