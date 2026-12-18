"""Safe, Page-ID-keyed Books enrichment and complete export helpers."""

import csv
import json
import re
import unicodedata
import zipfile
from collections import Counter
from pathlib import Path
from xml.etree import ElementTree as ET


MAIN_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
REL_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
PKG_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
NS = {"m": MAIN_NS, "r": REL_NS}
REVIEW_FIELDS = {
    "Year (Review)": ("number", "Published (Review)"),
    "Pages (Review)": ("number", "Total Pages (Review)"),
    "Genre (Review)": ("multi_select", "Genre (Review)"),
    "Meta-genre (Review)": ("select", "Meta-genre (Review)"),
}
REVIEW_SHEET = "К обновлению"


def _column_index(cell_ref):
    letters = re.match(r"[A-Z]+", cell_ref).group(0)
    value = 0
    for char in letters:
        value = value * 26 + ord(char) - 64
    return value - 1


def _xlsx_sheets(path):
    """Read XLSX cell values using the standard library (no macro execution)."""
    with zipfile.ZipFile(path) as archive:
        workbook = ET.fromstring(archive.read("xl/workbook.xml"))
        relationships = ET.fromstring(archive.read("xl/_rels/workbook.xml.rels"))
        rel_targets = {item.attrib["Id"]: item.attrib["Target"] for item in relationships.findall(f"{{{PKG_REL_NS}}}Relationship")}
        shared = []
        if "xl/sharedStrings.xml" in archive.namelist():
            strings = ET.fromstring(archive.read("xl/sharedStrings.xml"))
            shared = ["".join(node.text or "" for node in item.findall(".//m:t", NS)) for item in strings.findall("m:si", NS)]
        result = {}
        for sheet in workbook.findall("m:sheets/m:sheet", NS):
            target = rel_targets[sheet.attrib[f"{{{REL_NS}}}id"]].lstrip("/")
            if not target.startswith("xl/"):
                target = "xl/" + target
            root = ET.fromstring(archive.read(target))
            values = []
            for row in root.findall("m:sheetData/m:row", NS):
                cells = {}
                for cell in row.findall("m:c", NS):
                    value_node = cell.find("m:v", NS)
                    value = value_node.text if value_node is not None else ""
                    if cell.attrib.get("t") == "s" and value:
                        value = shared[int(value)]
                    elif cell.attrib.get("t") == "inlineStr":
                        value = "".join(node.text or "" for node in cell.findall(".//m:t", NS))
                    cells[_column_index(cell.attrib["r"])] = value
                values.append(cells)
            result[sheet.attrib["name"]] = values
    return result


def _rows_by_header(rows):
    if not rows:
        raise ValueError("The review worksheet is empty.")
    headers = {index: str(value).strip() for index, value in rows[0].items() if value not in (None, "")}
    return [
        {headers[index]: value for index, value in row.items() if index in headers}
        for row in rows[1:]
        if any(value not in (None, "") for value in row.values())
    ]


def _dictionary(sheets):
    rows = _rows_by_header(sheets.get("Словари", []))
    kinds, values = {}, {}
    for row in rows:
        kind = str(row.get("Тип", "")).strip()
        value = str(row.get("Значение", "")).strip()
        if kind and value:
            kinds.setdefault(kind, set()).add(value)
            values.setdefault(value, kind)
    return kinds


def _split_genres(value):
    genres = [part.strip() for part in str(value or "").split(";") if part.strip()]
    if not genres:
        raise ValueError("Genre (Review) is blank.")
    if len(genres) != len(set(genres)):
        raise ValueError("Genre (Review) contains a duplicate genre.")
    return genres


def load_review_workbook(path, *, allow_duplicate_page_ids=False):
    sheets = _xlsx_sheets(path)
    if REVIEW_SHEET not in sheets:
        raise ValueError(f"Workbook is missing worksheet {REVIEW_SHEET!r}.")
    rows = _rows_by_header(sheets[REVIEW_SHEET])
    dictionaries = _dictionary(sheets)
    if not dictionaries.get("Жанр") or not dictionaries.get("Метажанр"):
        raise ValueError("Workbook dictionary is missing Genre or Meta-genre values.")
    required = {"Page ID", *(source for _, source in REVIEW_FIELDS.values())}
    if not rows:
        raise ValueError("Review worksheet contains no records.")
    missing_columns = required - set(rows[0])
    if missing_columns:
        raise ValueError("Review worksheet is missing required columns: " + ", ".join(sorted(missing_columns)))
    records, ids = [], []
    for row_number, row in enumerate(rows, start=2):
        page_id = str(row.get("Page ID", "")).strip()
        if not page_id:
            raise ValueError(f"Row {row_number} has no Page ID.")
        ids.append(page_id)
        normalized = {"page_id": page_id}
        for name, (_, source) in REVIEW_FIELDS.items():
            raw = row.get(source)
            if raw is None or str(raw).strip() == "":
                raise ValueError(f"Row {row_number} has no value for {source}.")
            if name in ("Year (Review)", "Pages (Review)"):
                try:
                    number = float(raw)
                except (TypeError, ValueError):
                    raise ValueError(f"Row {row_number} has invalid numeric value for {source}.") from None
                if not number.is_integer():
                    raise ValueError(f"Row {row_number} has non-integer value for {source}.")
                normalized[name] = int(number)
            elif name == "Genre (Review)":
                genres = _split_genres(raw)
                if not set(genres) <= dictionaries["Жанр"]:
                    raise ValueError(f"Row {row_number} contains a genre absent from the workbook dictionary.")
                normalized[name] = genres
            else:
                value = str(raw).strip()
                if value not in dictionaries["Метажанр"]:
                    raise ValueError(f"Row {row_number} contains a meta-genre absent from the workbook dictionary.")
                normalized[name] = value
        records.append(normalized)
    duplicates = sorted(page_id for page_id, count in Counter(ids).items() if count > 1)
    if duplicates and not allow_duplicate_page_ids:
        raise ValueError(f"Duplicate Page IDs in workbook ({len(duplicates)}).")
    return records, dictionaries


def load_id_reconciliation_workbook(path):
    """Read only the stable identifier/title/author columns for diagnostics."""
    sheets = _xlsx_sheets(path)
    if REVIEW_SHEET not in sheets:
        raise ValueError(f"Workbook is missing worksheet {REVIEW_SHEET!r}.")
    rows = _rows_by_header(sheets[REVIEW_SHEET])
    if not rows:
        raise ValueError("Review worksheet contains no records.")
    required = {"Page ID", "Название", "Автор"}
    missing_columns = required - set(rows[0])
    if missing_columns:
        raise ValueError("Review worksheet is missing reconciliation columns: " + ", ".join(sorted(missing_columns)))
    return [{
        "page_id": str(row.get("Page ID", "") or ""),
        "source_title": str(row.get("Название", "") or ""),
        "source_author": str(row.get("Автор", "") or ""),
    } for row in rows]


def schema_additions(schema, review_records):
    properties = schema.get("properties", schema)
    additions = {}
    genre_options = sorted({genre for row in review_records for genre in row["Genre (Review)"]})
    meta_options = sorted({row["Meta-genre (Review)"] for row in review_records})
    specs = {
        "Year (Review)": ("number", {"format": "number"}),
        "Pages (Review)": ("number", {"format": "number"}),
        "Genre (Review)": ("multi_select", {"options": [{"name": x} for x in genre_options]}),
        "Meta-genre (Review)": ("select", {"options": [{"name": x} for x in meta_options]}),
    }
    for name, (kind, config) in specs.items():
        current = properties.get(name)
        if current:
            if current.get("type") != kind:
                raise ValueError(f"Existing property {name!r} has type {current.get('type')!r}, expected {kind!r}.")
            if kind in ("select", "multi_select"):
                existing_options = current.get(kind, {}).get("options", [])
                existing = {item["name"] for item in existing_options}
                missing = [option for option in config["options"] if option["name"] not in existing]
                if missing:
                    additions[name] = {kind: {"options": [
                        {key: value for key, value in option.items() if key in ("name", "color")}
                        for option in existing_options
                    ] + missing}}
        else:
            additions[name] = {kind: config}
    return additions


def page_update_payload(review):
    return {
        "Year (Review)": {"number": review["Year (Review)"]},
        "Pages (Review)": {"number": review["Pages (Review)"]},
        "Genre (Review)": {"multi_select": [{"name": x} for x in review["Genre (Review)"]]},
        "Meta-genre (Review)": {"select": {"name": review["Meta-genre (Review)"]}},
    }


def reconcile(review_records, notion_records):
    notion_by_id = {page.get("id"): page for page in notion_records}
    source_by_id = {row["page_id"]: row for row in review_records}
    missing = sorted(set(source_by_id) - set(notion_by_id))
    unexpected = sorted(set(notion_by_id) - set(source_by_id))
    mismatches = []
    for page_id in sorted(set(source_by_id) & set(notion_by_id)):
        expected = source_by_id[page_id]
        props = notion_by_id[page_id].get("properties", {})
        actual = {}
        for name, (kind, _) in REVIEW_FIELDS.items():
            prop = props.get(name, {})
            value = prop.get(kind)
            if kind == "multi_select":
                actual[name] = sorted(item.get("name", "") for item in value or [])
                expected_value = sorted(expected[name])
            elif kind == "select":
                actual[name] = (value or {}).get("name") if isinstance(value, dict) else None
                expected_value = expected[name]
            else:
                actual[name] = value
                expected_value = expected[name]
            if actual[name] != expected_value:
                mismatches.append({"page_id": page_id, "property": name, "expected": expected_value, "actual": actual[name]})
    return {"missing_page_ids": missing, "unexpected_page_ids": unexpected, "discrepancies": mismatches}


def id_reconciliation(review_records, notion_records):
    """Compare exact Page ID sets and titles/authors for every shared ID."""
    source_groups = {}
    notion_groups = {}
    excel_rows_missing_id = 0
    for row in review_records:
        if not row.get("page_id"):
            excel_rows_missing_id += 1
            continue
        source_groups.setdefault(row["page_id"], []).append(row)
    for page in notion_records:
        page_id = page.get("id")
        if page_id:
            notion_groups.setdefault(page_id, []).append(page)

    source_ids, notion_ids = set(source_groups), set(notion_groups)
    shared = source_ids & notion_ids
    title_author_discrepancies = []
    for page_id in sorted(shared):
        source_rows = source_groups[page_id]
        notion_pages = notion_groups[page_id]
        excel_values = {
            "Title": sorted((row.get("source_title", "") for row in source_rows), key=normalize_comparison_text),
            "Author": sorted((row.get("source_author", "") for row in source_rows), key=normalize_comparison_text),
        }
        notion_values = {
            "Title": sorted((_notion_page_title(page) for page in notion_pages), key=normalize_comparison_text),
            "Author": sorted((_notion_page_author(page) for page in notion_pages), key=normalize_comparison_text),
        }
        for field in ("Title", "Author"):
            normalized_excel = [normalize_comparison_text(value) for value in excel_values[field]]
            normalized_notion = [normalize_comparison_text(value) for value in notion_values[field]]
            if normalized_excel != normalized_notion:
                title_author_discrepancies.append({
                    "page_id": page_id,
                    "field": field,
                    "excel": excel_values[field],
                    "notion": notion_values[field],
                })

    return {
        "excel_total": len(review_records),
        "notion_total": len(notion_records),
        "matched_page_ids": len(shared),
        "missing_page_ids": sorted(source_ids - notion_ids),
        "extra_page_ids": sorted(notion_ids - source_ids),
        "excel_duplicate_ids": sorted(page_id for page_id, group in source_groups.items() if len(group) > 1),
        "notion_duplicate_ids": sorted(page_id for page_id, group in notion_groups.items() if len(group) > 1),
        "excel_rows_missing_id": excel_rows_missing_id,
        "notion_pages_missing_id": sum(1 for page in notion_records if not page.get("id")),
        "title_author_discrepancies": title_author_discrepancies,
    }


def normalize_comparison_text(value):
    """Normalize Unicode canonically and trim surrounding Unicode whitespace."""
    return unicodedata.normalize("NFC", str(value or "")).strip()


def _notion_page_title(page):
    for prop in page.get("properties", {}).values():
        if prop.get("type") == "title":
            return _property_display(prop)
    return ""


def _notion_page_author(page):
    properties = page.get("properties", {})
    author_prop = next((value for name, value in properties.items() if name.strip().casefold() in ("author", "автор")), None)
    return str(_property_display(author_prop) if author_prop else "")


def format_id_reconciliation_report(result, *, data_source_id, data_source_type, parent_type, parent_id, database_title, query_pages):
    """Format the read-only reconciliation as a complete Markdown report."""
    def id_list(ids):
        return [f"- `{page_id}`" for page_id in ids] or ["- None"]

    lines = [
        "# Books Notion ID Reconciliation", "",
        "Read-only report. No Notion schema or page values were changed.", "",
        f"- Configured data source ID (shortened): `{data_source_id}`",
        f"- Data source object type: `{data_source_type}`",
        f"- Parent object type: `{parent_type}`",
        f"- Parent object ID: `{parent_id}`",
        f"- Parent database title: **{database_title or '<unavailable>'}**",
        f"- Notion query pages: **{query_pages}** (retrieval completed through `has_more = false`)",
        f"- Total Excel records: **{result['excel_total']}**",
        f"- Total live Notion records: **{result['notion_total']}**",
        f"- Page IDs present in both: **{result['matched_page_ids']}**",
        f"- Excel Page IDs missing from Notion: **{len(result['missing_page_ids'])}**",
        f"- Notion Page IDs absent from Excel: **{len(result['extra_page_ids'])}**",
        f"- Duplicate Excel Page IDs: **{len(result['excel_duplicate_ids'])}**",
        f"- Duplicate Notion Page IDs: **{len(result['notion_duplicate_ids'])}**",
        f"- Excel rows with no Page ID: **{result['excel_rows_missing_id']}**",
        f"- Notion pages with no Page ID: **{result['notion_pages_missing_id']}**",
        f"- Title/author discrepancies on shared IDs: **{len(result['title_author_discrepancies'])}**",
        "", "## Excel Page IDs missing from Notion", "", *id_list(result["missing_page_ids"]),
        "", "## Notion Page IDs absent from Excel", "", *id_list(result["extra_page_ids"]),
        "", "## Duplicate Excel Page IDs", "", *id_list(result["excel_duplicate_ids"]),
        "", "## Duplicate Notion Page IDs", "", *id_list(result["notion_duplicate_ids"]),
        "", "## Title and author discrepancies", "",
    ]
    discrepancies = result["title_author_discrepancies"]
    if discrepancies:
        lines += ["| Page ID | Field | Excel value(s) | Notion value(s) |", "|---|---|---|---|"]
        lines.extend(
            f"| `{item['page_id']}` | {item['field']} | {_markdown_value(item['excel'])} | {_markdown_value(item['notion'])} |"
            for item in discrepancies
        )
    else:
        lines.append("- None")
    lines.append("")
    return "\n".join(lines)


def _markdown_value(value):
    return json.dumps(value, ensure_ascii=False).replace("|", "\\|").replace("\n", " ")


def _property_display(prop):
    kind = prop.get("type")
    value = prop.get(kind) if kind else None
    if kind in ("title", "rich_text"):
        return "".join(item.get("plain_text", item.get("text", {}).get("content", "")) for item in value or [])
    if kind in ("select", "status"):
        return (value or {}).get("name", "")
    if kind == "multi_select":
        return "; ".join(item.get("name", "") for item in value or [])
    if kind == "date":
        if not value:
            return ""
        return value.get("start", "") if not value.get("end") else f"{value.get('start', '')}/{value['end']}"
    if kind in ("people", "relation"):
        return "; ".join(item.get("name") or item.get("id", "") for item in value or [])
    if kind == "files":
        return "; ".join(item.get("name", "") for item in value or [])
    if kind == "formula" and isinstance(value, dict):
        return _json_scalar(value.get(value.get("type")))
    if kind == "rollup" and isinstance(value, dict):
        return _json_scalar(value.get(value.get("type")))
    return _json_scalar(value)


def _json_scalar(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, (str, int, float)):
        return value
    if isinstance(value, list):
        return "; ".join(str(_json_scalar(item)) for item in value)
    if isinstance(value, dict):
        return value.get("name") or value.get("url") or json.dumps(value, ensure_ascii=False, sort_keys=True)
    return str(value)


def export_records(records, output_dir, report, schema_properties=None):
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    names = sorted(set(schema_properties or {}) | {name for page in records for name in page.get("properties", {})})
    reserved = {"Page ID", "Title"}
    columns = ["Page ID", "Title", *[f"Property: {name}" if name in reserved else name for name in names]]
    csv_path = output_dir / "Books_Notion_Full_Export.csv"
    with csv_path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=columns)
        writer.writeheader()
        for page in records:
            props = page.get("properties", {})
            title = next((_property_display(prop) for prop in props.values() if prop.get("type") == "title"), "")
            row = {"Page ID": page.get("id", ""), "Title": title}
            row.update({(f"Property: {name}" if name in reserved else name): _property_display(props.get(name, {})) for name in names})
            writer.writerow(row)
    structured = {
        "data_source": "Books",
        "record_count": len(records),
        "pagination_complete": True,
        "records": [{"page_id": page.get("id"), "title": next((_property_display(p) for p in page.get("properties", {}).values() if p.get("type") == "title"), ""), "properties": page.get("properties", {}), "notion_payload": page} for page in records],
    }
    json_path = output_dir / "Books_Notion_Full_Export.json"
    json_path.write_text(json.dumps(structured, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    xlsx_path = output_dir / "Books_Notion_Full_Export.xlsx"
    _write_minimal_xlsx(xlsx_path, columns, records, names)
    report_path = output_dir / "Books_Notion_Update_Report.md"
    report_path.write_text(report, encoding="utf-8")
    return [xlsx_path, csv_path, json_path, report_path]


def _write_minimal_xlsx(path, columns, records, property_names):
    """Write a review workbook with readable values and an unmodified source order."""
    def xml_text(value):
        return (str(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;").replace("'", "&apos;"))
    def col_name(n):
        out = ""
        while n:
            n, rem = divmod(n - 1, 26)
            out = chr(65 + rem) + out
        return out
    rows = [columns]
    for page in records:
        props = page.get("properties", {})
        title = next((_property_display(prop) for prop in props.values() if prop.get("type") == "title"), "")
        row = [page.get("id", ""), title]
        row.extend(_property_display(props.get(name, {})) for name in property_names)
        rows.append(row)
    sheet_rows = []
    for ri, row in enumerate(rows, 1):
        cells = []
        for ci, value in enumerate(row, 1):
            address = f"{col_name(ci)}{ri}"
            if value is None or value == "":
                cells.append(f'<c r="{address}"/>')
            elif isinstance(value, bool):
                cells.append(f'<c r="{address}" t="b"><v>{1 if value else 0}</v></c>')
            elif isinstance(value, (int, float)):
                cells.append(f'<c r="{address}"><v>{value}</v></c>')
            else:
                cells.append(f'<c r="{address}" t="inlineStr"><is><t xml:space="preserve">{xml_text(value)}</t></is></c>')
        sheet_rows.append(f'<row r="{ri}">' + "".join(cells) + "</row>")
    widths = "".join(
        f'<col min="{i}" max="{i}" width="{min(50, max(14, max(len(str(row[i - 1])) for row in rows) + 2))}" customWidth="1"/>'
        for i in range(1, len(columns) + 1)
    )
    last_col = col_name(len(columns))
    sheet_xml = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="{MAIN_NS}"><sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews><cols>{widths}</cols><sheetData>{"".join(sheet_rows)}</sheetData><autoFilter ref="A1:{last_col}{len(rows)}"/></worksheet>'
    workbook_xml = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="{MAIN_NS}" xmlns:r="{REL_NS}"><sheets><sheet name="Books Export" sheetId="1" r:id="rId1"/></sheets></workbook>'
    rels = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="{PKG_REL_NS}"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>'
    root_rels = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="{PKG_REL_NS}"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>'
    content = f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>'
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", content)
        archive.writestr("_rels/.rels", root_rels)
        archive.writestr("xl/workbook.xml", workbook_xml)
        archive.writestr("xl/_rels/workbook.xml.rels", rels)
        archive.writestr("xl/worksheets/sheet1.xml", sheet_xml)
