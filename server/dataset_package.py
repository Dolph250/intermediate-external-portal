"""
dataset_package.py - builds the files inside a dataset download ZIP.

    <name>.<geojson|csv>      the data, in the dataset's own (built-in) format
    <name>_metadata.json      catalogue metadata, machine-readable
    <name>_metadata.csv       the same metadata as a table (opens in Excel)
    README.txt                a plain-language description of the whole dataset

Used by access_api.py (GET /data/{fqn}/download.zip). No database or web calls here:
it only formats what access_api.py has already read, so it is easy to test.
"""
import csv
import io
import json
import os
import time
import zipfile

GEOM_NAMES = {"geom", "geometry", "the_geom", "shape", "wkb_geometry", "geog"}
GEOMETRY_TYPES = {"GEOMETRY", "GEOGRAPHY", "POINT", "MULTIPOINT", "LINESTRING", "MULTILINESTRING",
                  "POLYGON", "MULTIPOLYGON"}
FORMATS = {"geojson": ("application/geo+json", "GeoJSON"), "csv": ("text/csv", "CSV")}
PUBLISHER = os.environ.get("PORTAL_PUBLISHER", "Rwanda Space Agency (RSA) GeoHub")
PORTAL_URL = os.environ.get("PUBLIC_PORTAL_URL", "")            # e.g. https://.../rsa-data-portal
CONTACT = os.environ.get("PORTAL_CONTACT_EMAIL", "")
# custom properties that are internal plumbing, not metadata for the public
INTERNAL = {p.strip() for p in os.environ.get(
    "ACCESS_INTERNAL_PROPERTIES", "agolItemId,portalStatus").split(",") if p.strip()}


# ------------------------------------------------------------------ helpers
def is_geometry(col):
    return (col.get("dataType") or "").upper() in GEOMETRY_TYPES or col["name"].lower() in GEOM_NAMES


def builtin_format(table):
    """A catalogue property "format" (geojson|csv) wins; else geometry -> GeoJSON, table -> CSV."""
    ext = table.get("extension") or {}
    chosen = str(ext.get("format") or ext.get("fileFormat") or "").strip().lower().lstrip(".")
    if chosen in FORMATS:
        return chosen
    if ext.get("agolItemId") or any(is_geometry(c) for c in table.get("columns") or []):
        return "geojson"
    return "csv"


def _iso(seconds):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(seconds))


def _plain(v):
    """Text for README/CSV cells: lists joined, dicts as JSON, None as empty."""
    if v is None:
        return ""
    if isinstance(v, (list, tuple)):
        return "; ".join(_plain(x) for x in v)
    if isinstance(v, dict):
        return json.dumps(v, ensure_ascii=False, default=str)
    return str(v)


def _walk(coords, box):
    if coords and isinstance(coords[0], (int, float)):
        x, y = coords[0], coords[1]
        box[0], box[1], box[2], box[3] = min(box[0], x), min(box[1], y), max(box[2], x), max(box[3], y)
    else:
        for c in coords or []:
            _walk(c, box)


def geometry_summary(features):
    types, box = {}, [180.0, 90.0, -180.0, -90.0]
    for f in features:
        g = f.get("geometry") or {}
        if g.get("type"):
            types[g["type"]] = types.get(g["type"], 0) + 1
            _walk(g.get("coordinates"), box)
    if not types:
        return None
    return {"geometryTypes": types, "crs": "EPSG:4326 (WGS 84, longitude/latitude)",
            "boundingBox": {"west": round(box[0], 6), "south": round(box[1], 6),
                            "east": round(box[2], 6), "north": round(box[3], 6)}}


def column_profile(cols, rows):
    """Per column: filled values, distinct values (up to 1000), min/max for numbers, examples."""
    out = {}
    for i, c in enumerate(cols):
        vals = [r[i] for r in rows if i < len(r) and r[i] not in (None, "")]
        nums = []
        for v in vals:
            if isinstance(v, bool):
                continue
            if isinstance(v, (int, float)):
                nums.append(v)
            else:
                try:
                    nums.append(float(str(v).replace(",", "")))
                except ValueError:
                    pass
        examples = []
        for v in vals:
            s = _plain(v)[:40]
            if s not in examples:
                examples.append(s)
            if len(examples) == 3:
                break
        p = {"filled": len(vals), "empty": len(rows) - len(vals),
             "distinct": len({_plain(v) for v in vals[:5000]}), "examples": examples}
        if vals and len(nums) == len(vals):
            p["min"], p["max"] = min(nums), max(nums)
        out[c] = p
    return out


# ------------------------------------------------------------------ the metadata
def metadata(table, fmt, name, records, total, req, note=None, geometry=None, profile=None, max_rows=None):
    tags = [t.get("tagFQN") for t in table.get("tags") or [] if t.get("tagFQN")]
    service = table.get("service") or {}
    ext = {k: v for k, v in (table.get("extension") or {}).items() if k not in INTERNAL}
    profile = profile or {}
    columns = []
    for c in table.get("columns") or []:
        in_file = not (fmt == "csv" and is_geometry(c))
        col = {"name": c["name"], "type": c.get("dataTypeDisplay") or c.get("dataType"),
               "description": c.get("description") or None, "inFile": in_file}
        if is_geometry(c) and fmt == "geojson":
            col["inFile"] = "as the GeoJSON geometry of each feature"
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
        "identifier": table.get("fullyQualifiedName"),
        "description": table.get("description") or "",
        "theme": next((t.split(".", 1)[1] for t in tags if t.startswith("Theme.")), None),
        "tags": tags,
        "owners": [o.get("displayName") or o.get("name") for o in table.get("owners") or []],
        "publisher": PUBLISHER,
        "source": service.get("displayName") or service.get("name"),
        "tableType": table.get("tableType"),
        "lastUpdated": _iso(table["updatedAt"] / 1000) if table.get("updatedAt") else None,
        "landingPage": f"{PORTAL_URL.rstrip('/')}/datasets/{table.get('fullyQualifiedName')}" if PORTAL_URL else None,
        "contact": CONTACT or None,
        "properties": ext,
        "spatial": geometry,
        "columns": columns,
        "distribution": {
            "file": f"{name}.{fmt}",
            "format": FORMATS[fmt][1],
            "mediaType": FORMATS[fmt][0],
            "encoding": "UTF-8",
            "crs": "EPSG:4326" if fmt == "geojson" else None,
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
            "accessValidUntil": time.strftime("%Y-%m-%d", time.gmtime(req["expires"])) if req.get("expires") else None,
        },
        "packageFiles": {
            f"{name}.{fmt}": "the data",
            f"{name}_metadata.json": "this metadata, machine-readable",
            f"{name}_metadata.csv": "the same metadata as a table",
            "README.txt": "a plain-language description of the dataset",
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


def metadata_csv(meta):
    """One row per fact: section, field, value, plus type/description/profile for columns."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["section", "field", "value", "type", "description", "in_file",
                "filled", "empty", "distinct", "min", "max", "examples"])
    for k in ("title", "name", "identifier", "description", "theme", "tags", "owners", "publisher",
              "source", "tableType", "lastUpdated", "landingPage", "contact"):
        w.writerow(["dataset", k, _plain(meta.get(k))] + [""] * 9)
    for k, v in (meta.get("properties") or {}).items():
        w.writerow(["property", k, _plain(v)] + [""] * 9)
    sp = meta.get("spatial")
    if sp:
        w.writerow(["spatial", "crs", sp["crs"]] + [""] * 9)
        w.writerow(["spatial", "geometryTypes", _plain(sp["geometryTypes"])] + [""] * 9)
        for k, v in sp["boundingBox"].items():
            w.writerow(["spatial", f"bbox_{k}", v] + [""] * 9)
    for c in meta["columns"]:
        p = c.get("profile") or {}
        w.writerow(["column", c["name"], "", _plain(c.get("type")), _plain(c.get("description")),
                    _plain(c.get("inFile")), p.get("filled", ""), p.get("empty", ""), p.get("distinct", ""),
                    p.get("min", ""), p.get("max", ""), _plain(p.get("examples"))])
    for sec in ("distribution", "download"):
        for k, v in (meta.get(sec) or {}).items():
            w.writerow([sec, k, _plain(v)] + [""] * 9)
    for k, v in meta["packageFiles"].items():
        w.writerow(["file", k, v] + [""] * 9)
    return "﻿" + buf.getvalue()                       # BOM so Excel reads accents


def _wrap(text, width=88, indent=""):
    words, lines, line = (text or "").split(), [], indent
    for wd in words:
        if len(line) + len(wd) + 1 > width and line.strip():
            lines.append(line.rstrip())
            line = indent
        line += wd + " "
    if line.strip():
        lines.append(line.rstrip())
    return "\n".join(lines) or indent + "-"


def readme(meta):
    name, fmt = meta["name"], meta["distribution"]["format"]
    data_file = meta["distribution"]["file"]
    d, dl = meta["distribution"], meta["download"]
    bar = "=" * 88
    out = [bar, meta["title"].upper(), f"{meta['identifier']}", f"Published by {meta['publisher']}", bar, ""]

    out += ["1. ABOUT THIS DATASET", "-" * 21, _wrap(meta["description"] or "No description in the catalogue."), ""]
    facts = [("Theme", meta.get("theme")), ("Tags", _plain(meta.get("tags"))), ("Owners", _plain(meta.get("owners"))),
             ("Source system", meta.get("source")), ("Last updated", meta.get("lastUpdated")),
             ("Landing page", meta.get("landingPage")), ("Contact", meta.get("contact"))]
    facts += [(k, _plain(v)) for k, v in (meta.get("properties") or {}).items()]
    width = max(len(k) for k, _ in facts)
    out += [f"  {k.ljust(width)} : {v}" for k, v in facts if v] + [""]

    out += ["2. WHAT IS IN THIS ZIP", "-" * 22]
    out += [f"  {f.ljust(32)} {desc}" for f, desc in meta["packageFiles"].items()] + [""]

    out += ["3. THE DATA FILE", "-" * 16,
            f"  File      : {data_file}",
            f"  Format    : {fmt} ({d['mediaType']}), {d['encoding']}",
            f"  Records   : {d['records']:,}" + (f" of {d['totalRecords']:,}" if d.get("totalRecords") is not None else "")
            + ("" if d["complete"] else "  (partial, see note)")]
    if d.get("crs"):
        out.append(f"  CRS       : {d['crs']}")
    if d.get("note"):
        out.append(_wrap("Note: " + d["note"], indent="  "))
    sp = meta.get("spatial")
    if sp:
        b = sp["boundingBox"]
        out += [f"  Geometry  : " + ", ".join(f"{t} ({n:,})" for t, n in sp["geometryTypes"].items()),
                f"  Extent    : west {b['west']}, south {b['south']}, east {b['east']}, north {b['north']}"]
    out.append("")

    out += ["4. COLUMNS (DATA DICTIONARY)", "-" * 28]
    for i, c in enumerate(meta["columns"], 1):
        p = c.get("profile") or {}
        out.append(f"  {i:>2}. {c['name']}  [{c.get('type') or 'unknown type'}]")
        if c.get("description"):
            out.append(_wrap(c["description"], indent="      "))
        if c.get("inFile") is False:
            out.append("      Not in the CSV file (geometry; download the layer as GeoJSON for shapes).")
        elif isinstance(c.get("inFile"), str):
            out.append(f"      Stored {c['inFile']}.")
        if p:
            stats = f"filled {p['filled']:,}, empty {p['empty']:,}, distinct {p['distinct']:,}"
            if "min" in p:
                stats += f", min {p['min']}, max {p['max']}"
            out.append(f"      {stats}")
            if p.get("examples"):
                out.append("      e.g. " + " | ".join(p["examples"]))
    out.append("")

    out += ["5. HOW TO OPEN IT", "-" * 17]
    if fmt == "GeoJSON":
        out += ["  QGIS        Layer > Add Layer > Add Vector Layer, choose " + data_file,
                "  ArcGIS Pro  Geoprocessing > JSON To Features, input " + data_file,
                "  Python      import geopandas as gpd; gdf = gpd.read_file('" + data_file + "')",
                "  R           sf::st_read('" + data_file + "')"]
    else:
        out += ["  Excel       Data > From Text/CSV, choose " + data_file + " (UTF-8)",
                "  Python      import pandas as pd; df = pd.read_csv('" + data_file + "')",
                "  R           read.csv('" + data_file + "', encoding = 'UTF-8')"]
    out += [f"  Metadata    {name}_metadata.json (code) or {name}_metadata.csv (Excel)", ""]

    lic = next((v for k, v in (meta.get("properties") or {}).items() if k.lower() in ("license", "licence")), None)
    year = (meta.get("lastUpdated") or dl["downloadedAt"])[:4]
    out += ["6. LICENCE, CITATION AND TERMS", "-" * 30,
            f"  Licence : {lic or 'See the dataset page or ask the data owner.'}",
            _wrap(f"Cite as: {PUBLISHER} ({year}). {meta['title']} [{fmt} dataset]. "
                  f"Identifier {meta['identifier']}. Downloaded {dl['downloadedAt'][:10]}.", indent="  "),
            _wrap("This copy was released to the person named below under an approved access request. "
                  "Use it for the purpose stated in that request and do not redistribute it without "
                  "permission from the data owner.", indent="  "), ""]

    out += ["7. THIS DOWNLOAD", "-" * 16,
            f"  Downloaded at : {dl['downloadedAt']}",
            f"  Downloaded by : {dl.get('downloadedBy') or '-'}",
            f"  Access request: {dl.get('accessRequest') or '-'}",
            f"  Usage         : {dl.get('usageType') or '-'}  {_plain(dl.get('purposes'))}",
            f"  Access valid until: {dl.get('accessValidUntil') or 'no end date'}", "", bar]
    return "\n".join(out) + "\n"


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
        z.writestr(f"{name}_metadata.csv", metadata_csv(meta).encode("utf-8"))
        z.writestr("README.txt", readme(meta).encode("utf-8"))
    return out.getvalue(), f"{name}.zip", records
