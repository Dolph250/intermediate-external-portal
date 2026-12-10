"""The metadata, and the ZIP.
Moved from dataset_package.py."""
import csv
import io
import json
import time
import zipfile
from dataset_package import CONTACT, PORTAL_URL, PUBLISHER
from dataset_package_values import _html_text, attributes_csv, description_parts, is_geometry, labelled_properties
from dataset_package_formats import EXPORTS, _iso, _plain, column_profile, geometry_summary

LATE = ()

# The names this section defines; dataset_package re-exports them (dataset_package.<name> works).
__all__ = (
    'metadata', '_md', 'HOW_TO', 'metadata_text', 'readme', 'build_zip',
)


# ------------------------------------------------------------------ the metadata
def metadata(table, fmt, name, records, total, req, note=None, geometry=None, profile=None, max_rows=None,
             files=None, geometry_in=None, raster=None):
    """fmt is a key of EXPORTS. files: {file name: what it holds} for the data part of the ZIP
    (default: one file <name>.<ext>). geometry_in: how geometry is stored in the data file
    (None = the geometry column is left out). raster: band / projection facts of an image."""
    spec = EXPORTS[fmt]
    if geometry_in is None and fmt in ("geojson", "shapefile", "gpkg", "kml"):
        geometry_in = {"geojson": "as the GeoJSON geometry of each feature", "shapefile": "as the shape of each record",
                       "gpkg": "in the geom column (GeoPackage geometry)", "kml": "as the Placemark geometry"}[fmt]
    files = files or {f"{name}.{spec['ext']}": "the data"}
    data_file = next(iter(files))
    tags = [t.get("tagFQN") for t in table.get("tags") or [] if t.get("tagFQN")]
    service = table.get("service") or {}
    ext = labelled_properties(table.get("extension"))
    plain_desc, summary = description_parts(table.get("description"))
    profile = profile or {}
    columns = []
    for c in table.get("columns") or []:
        col = {"name": c["name"], "type": c.get("dataTypeDisplay") or c.get("dataType"),
               "description": _html_text(c.get("description")) or None, "inFile": True}
        if is_geometry(c):
            col["inFile"] = geometry_in or False
        if c["name"] in profile:
            col["profile"] = profile[c["name"]]
        columns.append(col)
    # columns found in the data but not described in the catalogue
    known = {c["name"] for c in table.get("columns") or []}
    for k, p in profile.items():
        if k not in known:
            columns.append({"name": k, "type": None, "description": None, "inFile": True, "profile": p})

    meta = {
        "title": table.get("displayName") or table["name"],
        "name": table["name"],
        "description": plain_desc,
        "metadataSummary": summary or None,
        "theme": next((t.split(".", 1)[1] for t in tags if t.startswith("Theme.")), None),
        "tags": tags,
        # teams only: a person's name is not handed out with the data
        "owners": [o.get("displayName") or o.get("name") for o in table.get("owners") or [] if o.get("type", "team") == "team"],
        "publisher": PUBLISHER,
        "tableType": table.get("tableType"),
        "lastUpdated": _iso(table["updatedAt"] / 1000) if table.get("updatedAt") else None,
        "landingPage": f"{PORTAL_URL.rstrip('/')}/datasets/{table.get('fullyQualifiedName')}" if PORTAL_URL else None,
        "contact": CONTACT or None,
        "properties": ext,
        "spatial": geometry,
        **({"raster": raster} if raster else {}),
        "columns": columns,
        "distribution": {
            "file": data_file,
            "format": spec["label"],
            "mediaType": spec["media"],
            "encoding": None if fmt in ("geotiff", "gpkg", "xlsx", "shapefile") else "UTF-8",
            "crs": ("EPSG:4326" if geometry_in and fmt != "geotiff"
                    else (f"EPSG:{raster['srid']}" if raster and raster.get("srid") else None)),
            "records": records,
            "totalRecords": total,
            "complete": records >= (total or 0),
        },
        "download": {
            "downloadedAt": _iso(time.time()),
            "downloadedBy": req.get("email"),
            "accessRequest": req.get("id"),
            "usageType": req.get("usageType"),
            "purposes": req.get("purposes"),
            "accessValidUntil": time.strftime("%Y-%m-%d", time.localtime(req["expires"])) if req.get("expires") else None,
        },
        "packageFiles": {
            **files,
            f"{name}_metadata.json": "metadata of the dataset (JSON)",
            f"{name}_metadata.txt": "the same metadata as plain text (opens in any text editor)",
            f"{name}_attributes.csv": "the attributes (columns / bands) and what they mean (opens in Excel)",
            "README.md": "this description",
        },
    }
    notes = []
    if not meta["distribution"]["complete"]:
        notes.append(f"This file has the first {records} of {total} records"
                     + (f" (the download limit is {max_rows})" if max_rows else "") + ". Use the API for the rest.")
    if note:
        notes.append(note)
    if notes:
        meta["distribution"]["note"] = " ".join(notes)
    return meta


def _md(v):
    """Text safe for a Markdown table cell."""
    return _plain(v).replace("|", "\\|").replace("\n", " ").strip() or "-"


HOW_TO = {
    "GeoJSON": lambda f: [("QGIS", f"Layer > Add Layer > Add Vector Layer, choose `{f}`"),
                          ("ArcGIS Pro", f"Geoprocessing > JSON To Features, input `{f}`"),
                          ("Python", f"`import geopandas as gpd; gdf = gpd.read_file('{f}')`"),
                          ("R", f"`sf::st_read('{f}')`")],
    "Shapefile": lambda f: [("ArcGIS Pro", f"Map > Add Data, choose `{f}` (keep the .shx .dbf .prj next to it)"),
                            ("QGIS", f"drag `{f}` onto the map"),
                            ("Python", f"`import geopandas as gpd; gdf = gpd.read_file('{f}')`"),
                            ("R", f"`sf::st_read('{f}')`")],
    "GeoPackage": lambda f: [("ArcGIS Pro", f"Catalog > Add Folder Connection, open `{f}`, drag the layer onto the map"),
                             ("QGIS", f"drag `{f}` onto the map"),
                             ("Python", f"`import geopandas as gpd; gdf = gpd.read_file('{f}')`"),
                             ("R", f"`sf::st_read('{f}')`")],
    "KML / KMZ": lambda f: [("Google Earth", f"File > Open, choose `{f}` or the `.kmz`"),
                            ("ArcGIS Pro", f"Geoprocessing > KML To Layer, input the `.kmz` or `{f}`"),
                            ("QGIS", f"drag `{f}` onto the map")],
    "CSV": lambda f: [("Excel", f"Data > From Text/CSV, choose `{f}` (UTF-8)"),
                      ("Python", f"`import pandas as pd; df = pd.read_csv('{f}')`"),
                      ("R", f"`read.csv('{f}', encoding = 'UTF-8')`"),
                      ("QGIS", "Add Delimited Text Layer, geometry from the `geometry_wkt` column (WKT)"),
                      ("ArcGIS Pro", "XY Table To Point with the longitude / latitude columns (points)")],
    "Excel": lambda f: [("Excel", f"open `{f}` (sheet Data, sheet Metadata)"),
                        ("Python", f"`import pandas as pd; df = pd.read_excel('{f}', sheet_name='Data')`"),
                        ("R", f"`readxl::read_excel('{f}', sheet = 'Data')`")],
    "JSON": lambda f: [("Python", f"`import pandas as pd; df = pd.read_json('{f}')`"),
                       ("R", f"`jsonlite::fromJSON('{f}')`")],
    "GeoTIFF": lambda f: [("ArcGIS Pro", f"Map > Add Data, choose `{f}`"),
                          ("QGIS", f"Layer > Add Layer > Add Raster Layer, choose `{f}`"),
                          ("Python", f"`import rasterio; src = rasterio.open('{f}'); arr = src.read()`"),
                          ("R", f"`terra::rast('{f}')`")],
}


def metadata_text(meta):
    """<name>_metadata.txt: the metadata as plain text, every field under its display name."""
    rule = "-" * 60
    out = [meta["title"], "=" * min(max(len(meta["title"]), 20), 80), ""]
    for label, v in (("Description", meta.get("description")), ("Theme", meta.get("theme")),
                     ("Tags", _plain(meta.get("tags"))), ("Owners", _plain(meta.get("owners"))),
                     ("Publisher", meta.get("publisher")), ("Last updated", meta.get("lastUpdated")),
                     ("Landing page", meta.get("landingPage")), ("Contact", meta.get("contact"))):
        if v and not (label == "Theme" and "Theme" in (meta.get("properties") or {})):
            out.append(f"{label}: {v}")
    props = meta.get("properties") or {}
    if props:
        out += ["", "PROPERTIES", rule]
        for label, v in props.items():
            v = str(v).strip()
            out.append(f"{label}:" + (f"\n{v}" if "\n" in v or len(v) > 70 else f" {v}"))
    d = meta["distribution"]
    out += ["", "THE DATA", rule, f"File: {d['file']}", f"Format: {d['format']}",
            f"Records: {d['records']:,}" + (f" of {d['totalRecords']:,}" if d.get("totalRecords") is not None else "")]
    if d.get("crs"):
        out.append(f"Coordinate system: {d['crs']}")
    if d.get("note"):
        out.append(f"Note: {d['note']}")
    if meta.get("columns"):
        out += ["", "COLUMNS", rule]
        for i, c in enumerate(meta["columns"], 1):
            out.append(f"{i}. {c['name']} ({c.get('type') or '-'})" + (f": {c['description']}" if c.get("description") else ""))
    dl = meta.get("download") or {}
    out += ["", "THIS DOWNLOAD", rule, f"Downloaded at: {dl.get('downloadedAt')}"]
    for label, k in (("Downloaded by", "downloadedBy"), ("Access request", "accessRequest"),
                     ("Access valid until", "accessValidUntil")):
        if dl.get(k):
            out.append(f"{label}: {dl[k]}")
    return "\n".join(out) + "\n"


def readme(meta):
    """README.md: what the dataset is, what is in the ZIP, the data dictionary, how to open it."""
    name, fmt = meta["name"], meta["distribution"]["format"]      # fmt = the label, e.g. "GeoJSON"
    data_file = meta["distribution"]["file"]
    d, dl = meta["distribution"], meta["download"]
    out = [f"# {meta['title']}", "", f"Published by {meta['publisher']}", ""]

    out += ["## About this dataset", "", (meta["description"] or "No description in the catalogue.").replace("\n", "\n\n"), ""]
    facts = [("Theme", meta.get("theme")), ("Tags", _plain(meta.get("tags"))), ("Owners", _plain(meta.get("owners"))),
             ("Last updated", meta.get("lastUpdated")),
             ("Landing page", meta.get("landingPage")), ("Contact", meta.get("contact"))]
    facts += [(k, _plain(v)) for k, v in (meta.get("properties") or {}).items()]
    facts = [(k, v) for k, v in facts if v and not (k == "Theme" and "Theme" in (meta.get("properties") or {}))]
    if facts:
        out += ["| | |", "|---|---|", *[f"| **{k}** | {_md(v)} |" for k, v in facts], ""]

    out += ["## What is in this ZIP", "", "| File | Contents |", "|---|---|",
            *[f"| `{f}` | {_md(desc)} |" for f, desc in meta["packageFiles"].items()], ""]

    out += ["## The data", "", "| | |", "|---|---|", f"| **File** | `{data_file}` |",
            f"| **Format** | {fmt} (`{d['mediaType']}`){', ' + d['encoding'] if d.get('encoding') else ''} |",
            f"| **Records** | {d['records']:,}" + (f" of {d['totalRecords']:,}" if d.get("totalRecords") is not None else "")
            + ("" if d["complete"] else " (partial, see the note)") + " |"]
    if d.get("crs"):
        out.append(f"| **Coordinate system** | {d['crs']} |")
    sp = meta.get("spatial")
    if sp:
        b = sp["boundingBox"]
        out += [f"| **Geometry** | " + ", ".join(f"{t} ({n:,})" for t, n in sp["geometryTypes"].items()) + " |",
                f"| **Extent (WGS 84)** | west {b['west']}, south {b['south']}, east {b['east']}, north {b['north']} |"]
    rs = meta.get("raster")
    if rs:
        for k, v in [("Projection", f"EPSG:{rs['srid']}" if rs.get("srid") else None), ("Bands", rs.get("bandCount")),
                     ("Pixel type", rs.get("pixelType")),
                     ("Pixel size", " x ".join(str(x) for x in rs["pixelSize"]) if rs.get("pixelSize") else None)]:
            if v not in (None, ""):
                out.append(f"| **{k}** | {_md(v)} |")
    out.append("")
    if d.get("note"):
        out += [f"> **Note:** {d['note']}", ""]
    if rs and rs.get("bands"):
        out += ["### Bands", "", "| Band | Name | Pixel type | No data |", "|---|---|---|---|",
                *[f"| {b['band']} | {_md(b.get('name'))} | {_md(b.get('pixelType'))} | "
                  f"{'-' if b.get('noData') is None else b['noData']} |" for b in rs["bands"]], ""]

    if meta["columns"]:
        out += ["## Columns (data dictionary)", "", "| # | Column | Type | Description | Values |", "|---|---|---|---|---|"]
        for i, c in enumerate(meta["columns"], 1):
            p = c.get("profile") or {}
            desc = c.get("description") or ""
            if c.get("inFile") is False:
                desc += " *(geometry: not in this file)*"
            elif isinstance(c.get("inFile"), str):
                desc += f" *(stored {c['inFile']})*"
            vals = ""
            if p:
                vals = f"filled {p['filled']:,}, empty {p['empty']:,}, distinct {p['distinct']:,}"
                if "min" in p:
                    vals += f", min {p['min']}, max {p['max']}"
                if p.get("examples"):
                    vals += "; e.g. " + ", ".join(p["examples"])
            out.append(f"| {i} | `{c['name']}` | {_md(c.get('type'))} | {_md(desc)} | {_md(vals)} |")
        out.append("")

    out += ["## How to open it", "", "| Software | How |", "|---|---|",
            *[f"| {k} | {v} |" for k, v in HOW_TO.get(fmt, HOW_TO["CSV"])(data_file)],
            f"| Metadata | `{name}_metadata.json` (any JSON reader) or `{name}_metadata.txt` (any text editor) |",
            f"| Attributes | `{name}_attributes.csv` (Excel) |", ""]

    lic = (meta.get("properties") or {}).get("Terms Of Use")
    year = (meta.get("lastUpdated") or dl["downloadedAt"])[:4]
    out += ["## Licence, citation and terms", "",
            f"**Licence / terms of use:** {lic or 'see the dataset page or ask the data owner.'}", "",
            f"**Cite as:** {PUBLISHER} ({year}). *{meta['title']}* [{fmt} dataset]. "
            f"{meta.get('landingPage') or 'Geospatial Data Portal'}. Downloaded {dl['downloadedAt'][:10]}.", "",
            "This copy was released to the person named below under an approved access request. "
            "Use it for the purpose stated in that request and do not redistribute it without "
            "permission from the data owner.", ""]

    out += ["## This download", "", "| | |", "|---|---|",
            f"| **Downloaded at** | {dl['downloadedAt']} |",
            f"| **Downloaded by** | {_md(dl.get('downloadedBy'))} |",
            f"| **Access request** | {_md(dl.get('accessRequest'))} |",
            f"| **Usage** | {_md(dl.get('usageType'))} {_md(dl.get('purposes')) if dl.get('purposes') else ''} |",
            f"| **Access valid until** | {dl.get('accessValidUntil') or 'no end date'} |", ""]
    return "\n".join(out)


# ------------------------------------------------------------------ the ZIP
def build_zip(table, fmt, *, features=None, cols=None, rows=None, total=None, req=None,
              note=None, max_rows=None):
    """Returns (zip bytes, file name, record count). Give features (GeoJSON) or cols + rows (CSV)."""
    req = req or {}
    name = table.get("name") or (table.get("fullyQualifiedName") or "dataset").split(".")[-1]
    if fmt == "geojson":
        feats = [{"type": "Feature", "geometry": f.get("geometry"), "properties": f.get("properties") or {}}
                 for f in features or [] if f.get("geometry")]
        keys = []
        for f in feats[:500]:
            keys += [k for k in f["properties"] if k not in keys]
        prof_rows = [[f["properties"].get(k) for k in keys] for f in feats]
        body = json.dumps({"type": "FeatureCollection", "name": name, "features": feats},
                          default=str, ensure_ascii=False)
        records, geometry, profile = len(feats), geometry_summary(feats), column_profile(keys, prof_rows)
    else:
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(cols or [])
        w.writerows(rows or [])
        body = "﻿" + buf.getvalue()
        records, geometry, profile = len(rows or []), None, column_profile(cols or [], rows or [])

    meta = metadata(table, fmt, name, records, total if total is not None else records, req, note,
                    geometry, profile, max_rows)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(f"{name}.{fmt}", body.encode("utf-8"))
        z.writestr(f"{name}_metadata.json", json.dumps(meta, indent=2, default=str, ensure_ascii=False).encode("utf-8"))
        z.writestr(f"{name}_metadata.txt", metadata_text(meta).encode("utf-8"))
        z.writestr(f"{name}_attributes.csv", attributes_csv(meta))
        z.writestr("README.md", readme(meta).encode("utf-8"))
    return out.getvalue(), f"{name}.zip", records
