# Catalogue enrichment

Richer, consistent table descriptions in Collate, following the
**GeoHub Metadata Profile v1.0** and the layout of data.gov.rw:
summary · typical uses · units / sharing / data contact · metadata summary · known limitations.

| File | What it is |
|---|---|
| `catalogue_profile.xlsx` | One row per gisdb table, every profile field. **Amber = proposed value ending in `[confirm]`.** |
| `profile_data.py` | The first fill of that workbook (from the current Collate descriptions and the schema). |
| `enrich_catalogue.py` | Builds the descriptions; writes an import CSV, or pushes through the API. |

## Steps
1. **Review** `catalogue_profile.xlsx` (Data Steward, with the Data Owner for access levels):
   - check each amber value; correct it if needed and **delete `[confirm]`**;
   - fill what you know (data contact, temporal start/end, spatial resolution);
   - blank cells are simply not shown. Values still marked `[confirm]` are **never published**.
2. **Export** the schema from Collate (gisdb › public › ⋯ › Export → `databaseSchema.csv`) and preview:
   `python enrich_catalogue.py build --export databaseSchema.csv` → read `descriptions_preview.html`.
3. **Update Collate through the API (recommended):**
   `python enrich_catalogue.py push` (dry run, lists the tables that would change), then
   `python enrich_catalogue.py push --apply`.
   This changes **only the description** of each table (needs `COLLATE_HOST` / `COLLATE_TOKEN` in `.env`).

> **Avoid the CSV import for this.** Importing `databaseSchema_enriched.csv` (⋯ › Import) re-saves every
> table and its columns, and Collate then drops the stored **sample rows and profile** (row counts,
> column statistics). If you already imported: rerun the profiler, which writes them back -
> `cd D:\dbinfra\collate` then `python profile_gisdb.py`.

## Optional: the profile's custom properties
`python enrich_catalogue.py create-properties --apply` creates dataProvider, featureType, adminLevel,
region, boundingBox, temporalStart/End, updateFrequency, methodology, fileFormat, productType,
datasetVersion, crs, geometryType, spatialResolution and qualityNotes on the Table type
(needs `COLLATE_HOST` / `COLLATE_TOKEN` in `.env`). Then add `--with-properties` to `build`
(or use `push --with-properties --apply` instead of the CSV import).
