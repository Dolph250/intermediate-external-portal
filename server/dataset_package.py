"""
dataset_package.py - builds the files inside a dataset download ZIP.

    <name>.<ext>              the data, in the format the visitor chose (or the built-in one)
    <name>_metadata.json      catalogue metadata, machine-readable
    README.md                 a description of the dataset, its columns and how to open the file

Formats the visitor can choose (drop-down on the "Download" sub-tab,
GET /data/{fqn}/download/{format}):

    vector data (map layers)  geojson   GeoJSON, EPSG:4326
                              shapefile ESRI Shapefile (.shp .shx .dbf .prj .cpg), EPSG:4326
                              csv       attributes + geometry as WKT (and lon/lat for points)
                              kml       KML and KMZ (zipped KML) for Google Earth
                              gpkg      OGC GeoPackage (one SQLite file), EPSG:4326
    raster data (imagery)     geotiff   GeoTIFF in its own projection
    tables (no geometry)      csv, xlsx, json

Used by access_api.py. No database or web calls here: it only formats what
access_api.py has already read, so it is easy to test. Shapefile needs pyshp and
Excel needs openpyxl (pip install pyshp openpyxl); everything else is the standard library.
"""
import csv
import io
import json
import os
import sys
import re
import sqlite3
import struct
import tempfile
import time
import zipfile
from xml.sax.saxutils import escape as _xml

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


# Custom properties that describe people or internal workflow: never in a download.
PRIVATE = {"agolItemId", "agolUrl", "agolOwner", "geohubCataloguedBy", "geohubUpdatedBy", "isReady",
           "isCatalogued", "cataloguedBy", "cataloguedAt",
           "portalStatus", "coverImage",
           # internal ArcGIS plumbing: where the layer lives and how it is shared inside RSA
           "agolSharing", "agolLayerId"}
_PRIVATE_RX = re.compile(r"email|phone|contact|token|password|secret|user|cataloguedby|updatedby|owner"
                         r"|internal|credential|apikey|api_key|comment|reviewer|steward|confirm", re.I)
# (qualityNotes, methodology, lineage ... are framework metadata and stay public)
# inside a value: e-mail addresses and links to RSA's internal systems are removed
_EMAIL_RX = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
_INTERNAL_URL_RX = re.compile(r"https?://(localhost|127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|gh\.space\.gov\.rw)[^\s<>]*", re.I)


def _scrub(v):
    v = _INTERNAL_URL_RX.sub("", _EMAIL_RX.sub("", str(v)))
    return re.sub(r"[ \t]{2,}", " ", v).strip(" ,;")


# Table-level custom properties that may be published (allow-list; the same list as
# web/scripts/export-metadata.mjs and public_api.py): (key, display name, group), in display order.
# This is what "View More Metadata" shows and what a download's metadata (JSON / TXT / README)
# holds, under the display name, never the internal key (no "agol..." names for the public).
# Several keys can carry the same fact (an older or ArcGIS name): the first one with a value wins.
# Url, Item ID, Layer ID, Owner, Sharing, GH Catalogued / Updated By, Is Ready, licence, lineage
# and any property not listed here stay internal.
PUBLIC_TABLE_FIELDS = [
    ("adminLevel", "Spatial extent – Administrative level", "Coverage"),
    # Dates: when it was published, and the period the data describes (a dataset published in 2026 can
    # describe 2025). These three are always shown, "Not available" when the catalogue has no date.
    ("agolCreated", "Published", "Dates"),
    ("temporalStart", "Temporal extent – Start", "Dates"),
    ("temporalEnd", "Temporal extent – End", "Dates"),
    ("agolCredits", "Credits", "Use & licence"),
    ("agolKind", "Kind", "General"),
    ("agolExtent", "Spatial extent – Bounding box", "Coverage"),
    ("boundingBox", "Spatial extent – Bounding box", "Coverage"),
    ("agolGeometryType", "Geometry type", "Spatial"),
    ("geometryType", "Geometry type", "Spatial"),
    ("agolMetadataStandard", "Metadata Standard", "Quality & lineage"),
    ("agolModified", "Modified", "Quality & lineage"),
    ("agolRecordCount", "Record Count", "Spatial"),
    ("agolScale", "Scale", "Spatial"),
    ("agolSpatialReference", "Coordinate reference system", "Spatial"),
    ("crs", "Coordinate reference system", "Spatial"),
    ("agolSpatialResolution", "Spatial Resolution", "Spatial"),
    ("spatialResolution", "Spatial Resolution", "Spatial"),
    ("agolSummary", "Summary", "General"),
    ("agolTermsOfUse", "Terms Of Use", "Use & licence"),
    ("agolVisibleScale", "Visible Scale", "Spatial"),
    ("dataProvider", "Data Provider", "General"),
    ("dataqualityNotes", "Data quality notes", "Quality & lineage"),
    ("dataQualityNotes", "Data quality notes", "Quality & lineage"),
    ("qualityNotes", "Data quality notes", "Quality & lineage"),
    ("datasetVersion", "Version", "General"),
    ("methodology", "Methodology", "Quality & lineage"),
    ("region", "Spatial extent – Region", "Coverage"),
    ("productType", "Product type", "General"),
    ("updateFrequency", "Frequency", "General"),
    ("fileFormat", "Data format", "General"),
    ("featureType", "Feature Type", "General"),
]
FIELD_LABEL = {k: label for k, label, _ in PUBLIC_TABLE_FIELDS}
ALWAYS_SHOWN = ("agolCreated", "temporalStart", "temporalEnd")    # "Not available" when empty
NOT_AVAILABLE = "Not available"
DATE_KEYS = ("agolCreated", "agolModified", "temporalStart", "temporalEnd")
FIELD_GROUP = {k: group for k, _, group in PUBLIC_TABLE_FIELDS}
FIELD_ORDER = {k: i for i, (k, _, _) in enumerate(PUBLIC_TABLE_FIELDS)}
PUBLIC_TABLE_PROPERTIES = set(FIELD_LABEL) | {
    p.strip() for p in os.environ.get("PUBLIC_EXTRA_PROPERTIES", "").split(",") if p.strip()}


def source_label(service):
    """The source system as the public sees it: internal database names get the RSA name
    (rsadb -> RSA GeoHub). More pairs: set PUBLIC_SOURCE_NAMES=rsadb=RSA GeoHub;other=Other name"""
    name = (service or {}).get("displayName") or (service or {}).get("name")
    pairs = dict(p.split("=", 1) for p in os.environ.get("PUBLIC_SOURCE_NAMES", "rsadb=RSA GeoHub;RSA_GeoHub_Enterprise=RSA GeoHub Enterprise;geohub_enterprise=RSA GeoHub Enterprise").split(";") if "=" in p)
    pairs = {k.strip().lower(): v.strip() for k, v in pairs.items()}
    return pairs.get(str(name or "").lower(), name)

def public_properties(ext, allow_list=True):
    """Custom properties safe to hand out. allow_list (tables): only PUBLIC_TABLE_PROPERTIES;
    otherwise (columns): everything except people, accounts and internal flags. Lists flattened."""
    out = {}
    for k, v in (ext or {}).items():
        if allow_list and k not in PUBLIC_TABLE_PROPERTIES:
            continue
        if k in INTERNAL or k in PRIVATE or _PRIVATE_RX.search(k):
            continue
        if isinstance(v, list):
            v = ", ".join(str(x) for x in v)
        if isinstance(v, dict):                       # entity references etc.: show their name only
            v = v.get("displayName") or v.get("name") or ""
        if v in (None, ""):
            continue
        v = _scrub(v)
        if v:
            out[k] = v
    return out



# ---- values as the public reads them ------------------------------------------------------------
# working notes for the cataloguers ("[confirm]", "(... confirm with WASAC)") and the internal review
# verdict in quality notes (score, decision, failed checks) are not for the public
CONFIRM_RX = re.compile(r"\s*\[(confirm|to confirm|tbc|todo)[^\]]*\]", re.I)
INTERNAL_LINE_RX = re.compile(r"^\s*(\*\*)?(results|decision|review|scorecard)\b|provisional score|"
                              r"critical checks? failed|returned to provider|stays internal|decision:", re.I)


def text_with_lines(text):
    """HTML -> text that keeps its lines, **bold** and "- " bullets; internal review lines removed."""
    import html as _h
    t = str(text or "")
    t = re.sub(r"(?i)<\s*li[^>]*>", "\n- ", t)
    t = re.sub(r"(?i)<\s*(br\s*/?|/p|/div|/li|/h\d|/tr)\s*>", "\n", t)
    t = re.sub(r"(?i)<\s*/?\s*(strong|b)\s*>", "**", t)
    t = _h.unescape(re.sub(r"<[^>]+>", "", t))
    lines = [re.sub(r"[ \t]+", " ", x).strip() for x in t.splitlines()]
    lines = [x for x in lines if not INTERNAL_LINE_RX.search(x)]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def clean_value(key, v, rich=True):
    """A custom property value ready for the public: no placeholders or cataloguer notes, dates as
    YYYY-MM-DD, counts with thousands separators. rich=False drops the **bold** marks (JSON / TXT)."""
    v = text_with_lines(v)
    if re.match(r"\s*\[(confirm|to confirm|tbc|todo)", v, re.I):   # placeholder still to be confirmed
        return ""
    v = re.sub(r"\s*\([^()]*\bconfirm\b[^()]*\)", "", v, flags=re.I)
    v = CONFIRM_RX.sub("", v).strip(" ;,")
    if key == "agolRecordCount" and v.replace(",", "").isdigit():
        v = f"{int(v.replace(',', '')):,}"
    if key in DATE_KEYS:
        v = _as_date(v, keep_time=(key == "agolModified"))
    return v if rich else v.replace("**", "")


def _as_date(v, keep_time=False):
    """A date as YYYY-MM-DD: from epoch (ms or s), MM/DD/YYYY (the catalogue's date fields) or ISO."""
    v = str(v or "").strip()
    try:
        if v.isdigit() and len(v) >= 10:
            return time.strftime("%Y-%m-%d", time.gmtime(int(v) / (1000 if len(v) >= 13 else 1)))
        m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})$", v)
        if m:
            return f"{m.group(3)}-{int(m.group(1)):02d}-{int(m.group(2)):02d}"
        m = re.match(r"^(\d{4}-\d{2}-\d{2})[T ]", v)
        if m and not keep_time:
            return m.group(1)
    except (ValueError, OverflowError, OSError):
        pass
    return v


def key_label(key):
    """Display name of a table property: the public list, else made from its name (agolFooBar -> Foo bar)."""
    if key in FIELD_LABEL:
        return FIELD_LABEL[key]
    k = re.sub(r"^(agol|geohub)(?=[A-Z])", "", key)
    k = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|_", " ", k).strip()
    return k[:1].upper() + k[1:].lower() if k else key


def public_fields(ext, rich=True):
    """The table's public custom properties: [{key, label, group, value}] in display order, one per
    fact (the first of several keys with a value wins), labelled with the display name."""
    props = public_properties(ext)
    out, seen = [], set()
    for key, label, group in PUBLIC_TABLE_FIELDS:
        if label in seen or key not in props:
            continue
        v = clean_value(key, props[key], rich)
        if v:
            out.append({"key": key, "label": label, "group": group, "value": v})
            seen.add(label)
    for key in ALWAYS_SHOWN:                        # the dates: "Not available" rather than missing
        label = FIELD_LABEL[key]
        if label not in seen:
            pos = next((i for i, f in enumerate(out) if FIELD_ORDER.get(f["key"], 999) > FIELD_ORDER[key]), len(out))
            out.insert(pos, {"key": key, "label": label, "group": FIELD_GROUP[key], "value": NOT_AVAILABLE})
            seen.add(label)
    for key, v in props.items():                     # PUBLIC_EXTRA_PROPERTIES, if any were added
        if key not in FIELD_LABEL and key_label(key) not in seen:
            v = clean_value(key, v, rich)
            if v:
                out.append({"key": key, "label": key_label(key), "group": "Other", "value": v})
                seen.add(key_label(key))
    return out


def labelled_properties(ext):
    """{display name: value} for a download's metadata (plain text, no internal keys)."""
    return {f["label"]: f["value"] for f in public_fields(ext, rich=False)}


def _html_text(text):
    import html as _h
    t = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>|</h\d>", "\n", text or "")
    t = _h.unescape(re.sub(r"<[^>]+>", "", t))
    t = re.sub(r"[ \t]+", " ", t)
    return re.sub(r"\n\s*\n+", "\n", t).strip()


def description_parts(text):
    """(plain description, {label: value}) - the labelled lines of the RSA format
    ("Features covered: ...", "Data provider: ...") become a dictionary."""
    plain = _html_text(text)
    summary = {}
    for line in plain.split("\n"):
        m = re.match(r"^([A-Z][A-Za-z ,()/-]{2,40}):\s+(.+)$", line.strip())
        if m:
            summary[m.group(1).strip()] = m.group(2).strip()
    return plain, summary


def attributes_csv(meta):
    """<name>_attributes.csv: one row per attribute (column / band), for Excel."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["attribute", "type", "description", "in the data file"])
    for c in meta.get("columns") or []:
        w.writerow([c.get("name"), c.get("type") or "", c.get("description") or "",
                    "yes" if c.get("inFile") is True else (c.get("inFile") or "no")])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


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


# ------------------------------------------------------------------ formats the visitor can choose
# id -> label, file extension, media type, one line for the download button
EXPORTS = {
    "geojson":   {"label": "GeoJSON", "ext": "geojson", "media": "application/geo+json",
                  "about": "Web maps, QGIS, ArcGIS Pro, geopandas. One file, WGS 84."},
    "shapefile": {"label": "Shapefile", "ext": "shp", "media": "application/x-esri-shape",
                  "about": "ESRI Shapefile (.shp .shx .dbf .prj). ArcGIS Pro, ArcMap, QGIS."},
    "gpkg":      {"label": "GeoPackage", "ext": "gpkg", "media": "application/geopackage+sqlite3",
                  "about": "OGC GeoPackage: one file, full field names. QGIS, ArcGIS Pro."},
    "kml":       {"label": "KML / KMZ", "ext": "kml", "media": "application/vnd.google-earth.kml+xml",
                  "about": "Google Earth and most GPS / mobile mapping apps (.kml and zipped .kmz)."},
    "csv":       {"label": "CSV", "ext": "csv", "media": "text/csv",
                  "about": "Excel, R, pandas. Map layers include the geometry as WKT."},
    "xlsx":      {"label": "Excel", "ext": "xlsx",
                  "media": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                  "about": "Excel workbook with a Data sheet and a Metadata sheet."},
    "json":      {"label": "JSON", "ext": "json", "media": "application/json",
                  "about": "The rows as a JSON list of records, for code and web apps."},
    "geotiff":   {"label": "GeoTIFF", "ext": "tif", "media": "image/tiff",
                  "about": "Raster image in its own projection. ArcGIS Pro, QGIS, rasterio."},
}
FORMATS_BY_KIND = {
    "vector": ["geojson", "shapefile", "csv", "kml", "gpkg"],
    "table": ["csv", "xlsx", "json"],
    "raster": ["geotiff"],
}


_asking = set()


def map_kind(table):
    """'raster' / 'vector' / 'table' as the internal portal's map says (map_routes.py), or None
    when that code is not here or ArcGIS could not be asked (then nothing is remembered)."""
    fqn = table.get("fullyQualifiedName")
    if not fqn or fqn in _asking:                   # map_info itself asks is_raster: no loop
        return None
    _asking.add(fqn)
    try:
        import map_routes
        return map_routes.map_info(fqn).get("kind")
    except Exception as e:                          # noqa: BLE001
        print(f"[kind] the map could not tell what {fqn} is: {getattr(e, 'detail', e)}", file=sys.stderr)
        return None
    finally:
        _asking.discard(fqn)


def is_raster(table):
    """A raster / imagery dataset: tagged DataType.Raster, a PostGIS raster column, a raster file,
    or an ArcGIS image (image service, imagery layer, raster layer)."""
    tags = {t.get("tagFQN") for t in table.get("tags") or []}
    if "DataType.Raster" in tags:
        return True
    for c in table.get("columns") or []:
        if "raster" in f"{c.get('dataType') or ''} {c.get('dataTypeDisplay') or ''}".lower():
            return True
    ext = table.get("extension") or {}
    if str(ext.get("format") or ext.get("fileFormat") or "").lower().lstrip(".") in ("tif", "tiff", "geotiff"):
        return True
    try:
        import data_package
        # ArcGIS: agolKind / agolGeometryType = raster, an /ImageServer address, or (not recorded)
        # ArcGIS itself says the layer is an image
        if data_package.ext_says_raster(ext):
            return True
        if ext.get("agolItemId"):
            # The internal portal's own answer (map_routes.map_info, "View map"): the same rule
            # everywhere, so the dataset page, Visualize and the download always agree.
            said = map_kind(table)
            if said is not None:
                return said == "raster"
            return data_package.is_agol_raster(table)       # map code not available: ask ArcGIS here
    except ImportError:
        pass
    try:
        import data_package
        return bool(data_package.raster_file(table))
    except Exception:
        return False


def dataset_kind(table):
    """'raster', 'vector' (has geometry) or 'table'."""
    if is_raster(table):
        return "raster"
    return "vector" if builtin_format(table) == "geojson" else "table"


# names a data steward may type in the catalogue property "format" -> our format id
_FORMAT_ALIASES = {"geojson": "geojson", "json": "geojson", "shp": "shapefile", "shapefile": "shapefile",
                   "gpkg": "gpkg", "geopackage": "gpkg", "kml": "kml", "kmz": "kml", "csv": "csv",
                   "xlsx": "xlsx", "xls": "xlsx", "excel": "xlsx", "tif": "geotiff", "tiff": "geotiff",
                   "geotiff": "geotiff", "cog": "geotiff"}


def native_format(table):
    """The format the dataset is built / published in: the catalogue property "format" when it
    names a format we can deliver for this kind of data, else GeoTIFF (images), GeoJSON (map
    layers) or CSV (tables)."""
    kind = dataset_kind(table)
    ext = table.get("extension") or {}
    named = _FORMAT_ALIASES.get(str(ext.get("format") or ext.get("fileFormat") or "").strip().lower().lstrip("."))
    if named in FORMATS_BY_KIND[kind]:
        return named
    return {"raster": "geotiff", "vector": "geojson", "table": "csv"}[kind]


_WHY_NOT = {
    "raster": "This dataset is an image (raster). It can only be delivered as GeoTIFF; "
              "converting pixels to {label} is not possible here.",
    "vector": "{label} is for images (rasters). This dataset is a map layer of features, so it cannot be "
              "delivered as {label}." ,
    "table": "{label} needs geometry (points, lines or polygons) or pixels, and this dataset is a plain table.",
}


def format_menu(table):
    """Every format, in the order shown: the native format first, then the other formats this
    dataset can be converted to, then the ones that are not possible (with the reason)."""
    kind = dataset_kind(table)
    native = native_format(table)
    ok = FORMATS_BY_KIND[kind]
    order = [native] + [f for f in ok if f != native] + [f for f in EXPORTS if f not in ok]
    out = []
    for f in order:
        e = EXPORTS[f]
        item = {"id": f, "label": e["label"], "ext": e["ext"], "about": e["about"],
                "available": f in ok, "native": f == native}
        if f not in ok:
            if kind == "vector" and f in ("json", "xlsx"):
                item["reason"] = (f"{e['label']} is offered for plain tables. For vector data choose GeoJSON, "
                                  "Shapefile, CSV, KML / KMZ or GeoPackage, which keep the geometry.")
            else:
                item["reason"] = _WHY_NOT[kind].format(label=e["label"])
        out.append(item)
    return out


def download_formats(table):
    """The formats this dataset can be downloaded in, native format first."""
    return [f for f in format_menu(table) if f["available"]]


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


# ------------------------------------------------------------------ converters (vector)
def _ring(coords):
    return ", ".join(f"{p[0]} {p[1]}" for p in coords)


def to_wkt(g):
    """GeoJSON geometry -> WKT (what QGIS, PostGIS, shapely and ArcGIS read)."""
    if not g:
        return ""
    t, c = g.get("type"), g.get("coordinates")
    if t == "Point":
        return f"POINT ({c[0]} {c[1]})"
    if t == "MultiPoint":
        return "MULTIPOINT (" + ", ".join(f"({p[0]} {p[1]})" for p in c) + ")"
    if t == "LineString":
        return f"LINESTRING ({_ring(c)})"
    if t == "MultiLineString":
        return "MULTILINESTRING (" + ", ".join(f"({_ring(l)})" for l in c) + ")"
    if t == "Polygon":
        return "POLYGON (" + ", ".join(f"({_ring(r)})" for r in c) + ")"
    if t == "MultiPolygon":
        return "MULTIPOLYGON (" + ", ".join("(" + ", ".join(f"({_ring(r)})" for r in p) + ")" for p in c) + ")"
    if t == "GeometryCollection":
        return "GEOMETRYCOLLECTION (" + ", ".join(to_wkt(x) for x in g.get("geometries") or []) + ")"
    return ""


def _features_table(features):
    """features -> (columns, rows, geometries) with the attribute order of the first features."""
    cols = []
    for f in features[:500]:
        cols += [k for k in (f.get("properties") or {}) if k not in cols]
    rows = [[(f.get("properties") or {}).get(k) for k in cols] for f in features]
    return cols, rows, [f.get("geometry") for f in features]


def _cell_value(v):
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    if isinstance(v, (list, dict)):
        return json.dumps(v, ensure_ascii=False, default=str)
    return str(v)


def _csv_text(cols, rows):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(cols)
    w.writerows([[_cell_value(v) for v in r] for r in rows])
    return "﻿" + buf.getvalue()                       # BOM so Excel reads accents


def _vector_csv(features):
    """Attributes + longitude/latitude (points) + geometry_wkt."""
    cols, rows, geoms = _features_table(features)
    points = geoms and all((g or {}).get("type") == "Point" for g in geoms if g)
    head = cols + (["longitude", "latitude"] if points else []) + ["geometry_wkt"]
    out = []
    for r, g in zip(rows, geoms):
        extra = ([g["coordinates"][0], g["coordinates"][1]] if g else [None, None]) if points else []
        out.append(r + extra + [to_wkt(g)])
    return head, out


def _kml_coords(c):
    return " ".join(f"{p[0]},{p[1]}" + (f",{p[2]}" if len(p) > 2 else "") for p in c)


def _kml_geom(g):
    t, c = g.get("type"), g.get("coordinates")
    if t == "Point":
        return f"<Point><coordinates>{_kml_coords([c])}</coordinates></Point>"
    if t == "LineString":
        return f"<LineString><tessellate>1</tessellate><coordinates>{_kml_coords(c)}</coordinates></LineString>"
    if t == "Polygon":
        rings = [f"<outerBoundaryIs><LinearRing><coordinates>{_kml_coords(c[0])}</coordinates></LinearRing></outerBoundaryIs>"]
        rings += [f"<innerBoundaryIs><LinearRing><coordinates>{_kml_coords(r)}</coordinates></LinearRing></innerBoundaryIs>"
                  for r in c[1:]]
        return "<Polygon>" + "".join(rings) + "</Polygon>"
    parts = {"MultiPoint": "Point", "MultiLineString": "LineString", "MultiPolygon": "Polygon"}
    if t in parts:
        return "<MultiGeometry>" + "".join(_kml_geom({"type": parts[t], "coordinates": x}) for x in c) + "</MultiGeometry>"
    if t == "GeometryCollection":
        return "<MultiGeometry>" + "".join(_kml_geom(x) for x in g.get("geometries") or []) + "</MultiGeometry>"
    return ""


def to_kml(features, name, title=None):
    cols, rows, geoms = _features_table(features)
    label = next((c for c in cols if c.lower() in ("name", "title", "label", "nom", "izina")), None)
    out = ['<?xml version="1.0" encoding="UTF-8"?>', '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>',
           f"<name>{_xml(title or name)}</name>",
           '<Style id="f"><LineStyle><color>ff0ec2ff</color><width>2</width></LineStyle>'
           '<PolyStyle><color>59d79d00</color></PolyStyle>'
           '<IconStyle><color>ffd79d00</color><scale>0.8</scale></IconStyle></Style>']
    for i, (r, g) in enumerate(zip(rows, geoms), 1):
        if not g:
            continue
        props = dict(zip(cols, r))
        nm = props.get(label) if label else None
        data = "".join(f'<Data name="{_xml(str(k))}"><value>{_xml(str(_cell_value(v)))}</value></Data>'
                       for k, v in props.items() if v is not None)
        out.append(f"<Placemark><name>{_xml(str(nm if nm is not None else i))}</name><styleUrl>#f</styleUrl>"
                   f"<ExtendedData>{data}</ExtendedData>{_kml_geom(g)}</Placemark>")
    out.append("</Document></kml>")
    return "\n".join(out)


# ---- GeoPackage (pure Python: SQLite + GeoPackage binary geometry)
_WKB = {"Point": 1, "LineString": 2, "Polygon": 3, "MultiPoint": 4, "MultiLineString": 5,
        "MultiPolygon": 6, "GeometryCollection": 7}
_GPKG_KIND = {"Point": "points", "MultiPoint": "points", "LineString": "lines", "MultiLineString": "lines",
              "Polygon": "polygons", "MultiPolygon": "polygons"}
_MULTI = {"Point": "MultiPoint", "LineString": "MultiLineString", "Polygon": "MultiPolygon"}


def _wkb(g):
    t, c = g["type"], g.get("coordinates")
    head = struct.pack("<BI", 1, _WKB[t])
    pt = lambda p: struct.pack("<dd", float(p[0]), float(p[1]))
    pts = lambda ps: struct.pack("<I", len(ps)) + b"".join(pt(p) for p in ps)
    if t == "Point":
        return head + pt(c)
    if t == "LineString":
        return head + pts(c)
    if t == "Polygon":
        return head + struct.pack("<I", len(c)) + b"".join(pts(r) for r in c)
    if t in ("MultiPoint", "MultiLineString", "MultiPolygon"):
        part = {"MultiPoint": "Point", "MultiLineString": "LineString", "MultiPolygon": "Polygon"}[t]
        return head + struct.pack("<I", len(c)) + b"".join(_wkb({"type": part, "coordinates": x}) for x in c)
    geoms = g.get("geometries") or []
    return head + struct.pack("<I", len(geoms)) + b"".join(_wkb(x) for x in geoms)


def _gpkg_blob(g):
    box = [float("inf"), float("inf"), float("-inf"), float("-inf")]
    _walk(g.get("coordinates") if g.get("type") != "GeometryCollection" else
          [x.get("coordinates") for x in g.get("geometries") or []], box)
    # magic, version 0, flags: little endian (bit 0) + envelope [minx, maxx, miny, maxy] (bits 1-3 = 1)
    return b"GP" + bytes([0, 0b00000011]) + struct.pack("<i", 4326) + \
        struct.pack("<dddd", box[0], box[2], box[1], box[3]) + _wkb(g)


def _sql_name(name, used):
    base = re.sub(r"[^A-Za-z0-9_]", "_", str(name)) or "field"
    if base[0].isdigit():
        base = "f_" + base
    out, n = base, 2
    while out.lower() in used:
        out, n = f"{base}_{n}", n + 1
    used.add(out.lower())
    return out


def to_gpkg(features, name, title=None, description=""):
    """An OGC GeoPackage 1.2 file (bytes) in EPSG:4326. One table per geometry kind (points,
    lines, polygons); single and multi parts of one kind are stored as multi, so ArcGIS Pro
    sees one geometry type per layer."""
    cols, rows, geoms = _features_table(features)
    groups = {}
    for r, g in zip(rows, geoms):
        kind = _GPKG_KIND.get((g or {}).get("type"))
        if kind:
            groups.setdefault(kind, []).append((r, g))
    if not groups:
        raise ValueError("no point, line or polygon features to write")
    fd, path = tempfile.mkstemp(suffix=".gpkg")
    os.close(fd)
    try:
        con = sqlite3.connect(path)
        cur = con.cursor()
        cur.execute("PRAGMA application_id = 1196444487")      # 'GPKG'
        cur.execute("PRAGMA user_version = 10200")
        cur.executescript("""
            CREATE TABLE gpkg_spatial_ref_sys (srs_name TEXT NOT NULL, srs_id INTEGER PRIMARY KEY,
                organization TEXT NOT NULL, organization_coordsys_id INTEGER NOT NULL,
                definition TEXT NOT NULL, description TEXT);
            CREATE TABLE gpkg_contents (table_name TEXT NOT NULL PRIMARY KEY, data_type TEXT NOT NULL,
                identifier TEXT UNIQUE, description TEXT DEFAULT '',
                last_change DATETIME NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
                min_x DOUBLE, min_y DOUBLE, max_x DOUBLE, max_y DOUBLE, srs_id INTEGER,
                CONSTRAINT fk_gc_r_srs_id FOREIGN KEY (srs_id) REFERENCES gpkg_spatial_ref_sys(srs_id));
            CREATE TABLE gpkg_geometry_columns (table_name TEXT NOT NULL, column_name TEXT NOT NULL,
                geometry_type_name TEXT NOT NULL, srs_id INTEGER NOT NULL, z TINYINT NOT NULL, m TINYINT NOT NULL,
                CONSTRAINT pk_geom_cols PRIMARY KEY (table_name, column_name));
        """)
        cur.executemany("INSERT INTO gpkg_spatial_ref_sys VALUES (?,?,?,?,?,?)", [
            ("Undefined cartesian SRS", -1, "NONE", -1, "undefined", "undefined cartesian coordinate reference system"),
            ("Undefined geographic SRS", 0, "NONE", 0, "undefined", "undefined geographic coordinate reference system"),
            ("WGS 84 geodetic", 4326, "EPSG", 4326,
             'GEOGCS["WGS 84",DATUM["WGS_1984",SPHEROID["WGS 84",6378137,298.257223563,AUTHORITY["EPSG","7030"]],'
             'AUTHORITY["EPSG","6326"]],PRIMEM["Greenwich",0,AUTHORITY["EPSG","8901"]],UNIT["degree",0.0174532925199433,'
             'AUTHORITY["EPSG","9122"]],AUTHORITY["EPSG","4326"]]', "longitude/latitude coordinates in decimal degrees")])
        # column types from the values
        types = []
        for i in range(len(cols)):
            vals = [r[i] for r in rows if r[i] is not None]
            if vals and all(isinstance(v, bool) for v in vals):
                types.append("BOOLEAN")
            elif vals and all(isinstance(v, int) and not isinstance(v, bool) for v in vals):
                types.append("INTEGER")
            elif vals and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in vals):
                types.append("REAL")
            else:
                types.append("TEXT")
        used = {"fid", "geom"}
        names = [_sql_name(c, used) for c in cols]
        base = _sql_name(name, set())
        for kind, items in groups.items():
            table = base if len(groups) == 1 else f"{base}_{kind}"
            gtypes = {g["type"] for _, g in items}
            single = next(iter(gtypes)) if len(gtypes) == 1 else None
            gtype = (single or _MULTI.get(next(t for t in gtypes if t in _MULTI))).upper()
            colsql = "".join(f', "{n}" {t}' for n, t in zip(names, types))
            cur.execute(f'CREATE TABLE "{table}" (fid INTEGER PRIMARY KEY AUTOINCREMENT, geom {gtype}{colsql})')
            box = [float("inf"), float("inf"), float("-inf"), float("-inf")]
            batch = []
            for r, g in items:
                if not single and g["type"] in _MULTI:          # promote to multi so the layer has one type
                    g = {"type": _MULTI[g["type"]], "coordinates": [g["coordinates"]]}
                _walk(g["coordinates"], box)
                batch.append([_gpkg_blob(g)] + [
                    (int(v) if t == "BOOLEAN" and v is not None else
                     v if v is None or t in ("INTEGER", "REAL") else str(_cell_value(v))) for v, t in zip(r, types)])
            marks = ", ".join("?" * (len(names) + 1))
            quoted = "".join(f', "{n}"' for n in names)
            cur.executemany(f'INSERT INTO "{table}" (geom{quoted}) VALUES ({marks})', batch)
            cur.execute("INSERT INTO gpkg_contents (table_name, data_type, identifier, description, "
                        "min_x, min_y, max_x, max_y, srs_id) VALUES (?, 'features', ?, ?, ?, ?, ?, ?, 4326)",
                        (table, (title or name) + ("" if len(groups) == 1 else f" ({kind})"),
                         (description or "")[:2000], *box))
            cur.execute("INSERT INTO gpkg_geometry_columns VALUES (?, 'geom', ?, 4326, 0, 0)", (table, gtype))
        con.commit()
        con.close()
        with open(path, "rb") as fh:
            return fh.read()
    finally:
        try:
            os.remove(path)
        except OSError:
            pass


def to_xlsx(cols, rows, meta):
    """Excel workbook: sheet Data (the rows) and sheet Metadata (key facts + data dictionary)."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    wb = Workbook()
    ws = wb.active
    ws.title = "Data"
    head, fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="0B3C5D")
    ws.append([str(c) for c in cols])
    for c in ws[1]:
        c.font, c.fill = head, fill
    clean = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
    for r in rows:
        ws.append([clean.sub("", v)[:32000] if isinstance(v, str) else _cell_value(v) for v in r])
    ws.freeze_panes = "A2"
    for i, col in enumerate(cols, 1):
        ws.column_dimensions[get_column_letter(i)].width = min(max(len(str(col)) + 4, 12), 40)
    m = wb.create_sheet("Metadata")
    m.column_dimensions["A"].width, m.column_dimensions["B"].width, m.column_dimensions["C"].width = 24, 40, 70
    m.append(["Field", "Value"])
    for c in m[1]:
        c.font, c.fill = head, fill
    for k, label in (("title", "Title"), ("description", "Description"), ("theme", "Theme"), ("tags", "Tags"),
                     ("owners", "Owners"), ("publisher", "Publisher"), ("lastUpdated", "Last updated"),
                     ("landingPage", "Landing page")):
        m.append([label, _plain(meta.get(k))])
    for label, v in (meta.get("properties") or {}).items():      # custom properties, by display name
        m.append([label, _plain(v)])
    for k, v in (meta.get("distribution") or {}).items():
        m.append([f"distribution: {k}", _plain(v)])
    m.append([])
    m.append(["Column", "Type", "Description"])
    for c in m[m.max_row]:
        c.font, c.fill = head, fill
    for c in meta.get("columns") or []:
        m.append([c["name"], _plain(c.get("type")), _plain(c.get("description"))])
    for row in m.iter_rows(min_col=2, max_col=3):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


class _Flat:
    """Lets data_package._write_shapefile write its files at the root of our ZIP."""
    def __init__(self, zf):
        self.zf = zf

    def writestr(self, name, data):
        self.zf.writestr(name.split("/", 1)[-1], data)


# ------------------------------------------------------------------ the ZIP, in a chosen format
def build_export(table, fmt, *, features=None, cols=None, rows=None, raster=None, total=None, req=None,
                 note=None, max_rows=None):
    """Returns (zip bytes, file name, record count) with the data in format `fmt` (a key of EXPORTS).
    Give features (map layers), cols + rows (tables) or raster (from data_package.read_dataset)."""
    if fmt not in EXPORTS:
        raise ValueError(f"unknown format {fmt}")
    req = req or {}
    name = table.get("name") or (table.get("fullyQualifiedName") or "dataset").split(".")[-1]
    title = table.get("displayName") or name
    ext = EXPORTS[fmt]["ext"]
    data = {}                                  # file name in the ZIP -> bytes
    files = {}                                 # file name -> what it holds (README / metadata)
    geometry = profile = raster_info = geometry_in = None

    if fmt == "geotiff":
        if not raster:
            raise ValueError("this dataset is not an image")
        import data_package
        raster_info = raster.get("info") or None
        src_ext = raster.get("ext") or ".tif"
        if raster.get("path"):
            with open(raster["path"], "rb") as fh:
                data[f"{name}{src_ext}"] = fh.read()
            files[f"{name}{src_ext}"] = "the image, as stored by the Rwanda Space Agency"
        elif raster.get("bytes"):
            names = {b["band"]: b["name"] for b in (raster_info or {}).get("bands") or [] if b.get("name")}
            data[f"{name}.tif"] = data_package.tiff_band_names(raster["bytes"], names)
            files[f"{name}.tif"] = "the image as one GeoTIFF (all tiles merged, original projection)"
        else:
            for i, t in enumerate(raster.get("tiles") or [], 1):
                data[f"tiles/{name}_{i:04d}.tif"] = t
            files[f"tiles/{name}_0001.tif ..."] = (f"the image as {len(raster.get('tiles') or [])} GeoTIFF tiles "
                                                   "(merge them in QGIS: Raster > Miscellaneous > Build Virtual Raster; "
                                                   "in ArcGIS Pro: Mosaic To New Raster)")
        records = 1 if not raster.get("tiles") else len(raster["tiles"])
        total = records
        if raster_info and raster_info.get("extentWGS84"):
            geometry = {"crs": f"EPSG:{raster_info.get('srid')}" if raster_info.get("srid") else "see the GeoTIFF",
                        "geometryTypes": {"Raster": 1}, "boundingBox": _bbox_of(raster_info["extentWGS84"])}
    elif features is not None:
        feats = [{"type": "Feature", "geometry": f.get("geometry"), "properties": f.get("properties") or {}}
                 for f in features if f.get("geometry")]
        records, geometry = len(feats), geometry_summary(feats)
        fc, fr, _ = _features_table(feats)
        profile = column_profile(fc, fr)
        if fmt == "geojson":
            data[f"{name}.geojson"] = json.dumps({"type": "FeatureCollection", "name": name, "features": feats},
                                                 default=str, ensure_ascii=False).encode("utf-8")
        elif fmt == "shapefile":
            import data_package
            try:
                import shapefile  # noqa: F401
            except ImportError:
                raise RuntimeError("Shapefile export needs pyshp on the server (pip install pyshp).")
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as tmp:
                written = data_package._write_shapefile(_Flat(tmp), name, fc, [[_cell_value(v) for v in r] for r in fr],
                                                        [f["geometry"] for f in feats])
            with zipfile.ZipFile(io.BytesIO(buf.getvalue())) as tmp:
                for n in tmp.namelist():
                    data[n] = tmp.read(n)
            for n in data:
                if n.endswith(".shp"):
                    files[n] = "the features (with .shx index, .dbf attributes, .prj WGS 84, .cpg UTF-8)"
            if written:
                note = ((note + " ") if note else "") + "Shapefile: " + "; ".join(written) + "."
        elif fmt == "gpkg":
            data[f"{name}.gpkg"] = to_gpkg(feats, name, title, table.get("description") or "")
        elif fmt == "kml":
            doc = to_kml(feats, name, title).encode("utf-8")
            kmz = io.BytesIO()
            with zipfile.ZipFile(kmz, "w", zipfile.ZIP_DEFLATED) as k:
                k.writestr("doc.kml", doc)                     # Google Earth looks for doc.kml
            data[f"{name}.kml"] = doc
            data[f"{name}.kmz"] = kmz.getvalue()
            files[f"{name}.kml"] = "the features as KML (WGS 84)"
            files[f"{name}.kmz"] = "the same KML, zipped (KMZ)"
        elif fmt in ("csv", "xlsx"):
            head, out = _vector_csv(feats)
            geometry_in = "as WKT text in the geometry_wkt column" + (
                " (and longitude / latitude)" if "longitude" in head else "")
            if fmt == "csv":
                data[f"{name}.csv"] = _csv_text(head, out).encode("utf-8")
            else:
                data["__xlsx__"] = (head, out)
        elif fmt == "json":
            data[f"{name}.json"] = json.dumps([f["properties"] for f in feats], default=str,
                                              ensure_ascii=False, indent=1).encode("utf-8")
        else:
            raise ValueError(f"{EXPORTS[fmt]['label']} is not available for map layers")
    else:
        cols, rows = cols or [], rows or []
        records, profile = len(rows), column_profile(cols, rows)
        if fmt == "csv":
            data[f"{name}.csv"] = _csv_text(cols, rows).encode("utf-8")
        elif fmt == "json":
            data[f"{name}.json"] = json.dumps([dict(zip(cols, [_cell_value(v) for v in r])) for r in rows],
                                              default=str, ensure_ascii=False, indent=1).encode("utf-8")
        elif fmt == "xlsx":
            data["__xlsx__"] = (cols, rows)
        else:
            raise ValueError(f"{EXPORTS[fmt]['label']} needs geometry, and this dataset is a plain table")

    if not files:
        files = {f"{name}.{ext}": "the data"}
    meta = metadata(table, fmt, name, records, total if total is not None else records, req, note,
                    geometry, profile, max_rows, files=files, geometry_in=geometry_in, raster=raster_info)
    if "__xlsx__" in data:
        data[f"{name}.xlsx"] = to_xlsx(*data.pop("__xlsx__"), meta)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for n, b in data.items():
            z.writestr(n, b)
        z.writestr(f"{name}_metadata.json", json.dumps(meta, indent=2, default=str, ensure_ascii=False).encode("utf-8"))
        z.writestr(f"{name}_metadata.txt", metadata_text(meta).encode("utf-8"))
        z.writestr(f"{name}_attributes.csv", attributes_csv(meta))
        z.writestr("README.md", readme(meta).encode("utf-8"))
    return out.getvalue(), f"{name}_{fmt}.zip", records


def _bbox_of(g):
    box = [180.0, 90.0, -180.0, -90.0]
    _walk((g or {}).get("coordinates"), box)
    return {"west": round(box[0], 6), "south": round(box[1], 6), "east": round(box[2], 6), "north": round(box[3], 6)}
