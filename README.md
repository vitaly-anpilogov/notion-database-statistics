# notion-database-statistics
Notion Statistic for poor people

## Safe Books enrichment and full export

`update_books.py` uses the existing `NotionClient`, `NOTION_TOKEN`, and
`BOOKS_DATA_SOURCE_ID`. It reads `К обновлению` from the reviewed workbook,
matches solely on Page ID, updates only the four `Review` properties, reads all
pages back, and exports all current Books properties.

### Local execution

Install the project dependency and make the existing environment variables
available to the process through your approved local secret manager or shell
environment. Do not put the token in source files or command history.

```sh
python3 -m pip install -r requirements.txt
python3 update_books.py --workbook /path/to/Books_update_review_v3.21.xlsx
```

The default is a dry run. It checks the data source parent is named
`Reading Book Tracker`, validates the 530 workbook records and dictionaries, retrieves the complete
Notion data source, and reports the matching plan without writing.

For a strictly read-only Page ID, title, and author comparison that can inspect
the configured source even when its parent title differs, run:

```sh
python3 update_books.py --workbook /path/to/Books_update_review_v3.21.xlsx --reconcile-only
```

This mode does not bypass or alter the normal `Books` identity gate; it is a
separate diagnostic path that only retrieves the source/database metadata and
paginated records, then saves `Books_Notion_ID_Reconciliation.md`.

To apply, first verify in the Notion integration settings that the connection
is shared with the Books database and has read content, update content, and
schema/database update access. These write grants cannot be proven from a
read-only API call. Then run:

```sh
python3 update_books.py --workbook /path/to/Books_update_review_v3.21.xlsx --apply --permissions-confirmed
```

`--apply` is required to write, and `--permissions-confirmed` is an additional
explicit assertion that the required Notion grants have been checked. The
command adds missing properties/options without changing existing fields,
updates pages by Page ID, then re-queries the full data source for independent
verification. On completion, the four named deliverables are written to the
project directory. The command exits unsuccessfully if the read-back has
discrepancies or required options/types are absent.

### GitHub Actions

Place the reviewed workbook at the repository-relative path
`inputs/Books_update_review_v3.21.xlsx` (or another committed path), then
dispatch **Update Books Database**. Choose `reconcile` for the read-only ID,
title, and author comparison. The workflow uses the existing
`NOTION_TOKEN` repository secret and `BOOKS_DATA_SOURCE_ID` repository
variable. Choose `dry-run` first. For an apply run, select `apply` and confirm
both the update authorization and the Notion permissions checkbox inputs.
The workflow uploads the XLSX, CSV, JSON, and Markdown report as the
`books-update-and-full-export` artifact after the run.

The existing **Diagnose Books Database** workflow remains unchanged.

### Tests

Run the mocked unit suite without connecting to Notion:

```sh
python3 -m unittest discover -s tests -v
```
