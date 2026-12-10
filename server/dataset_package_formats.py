"""Formats the visitor can choose, and column profiles.
Moved from dataset_package.py."""
import json
import sys
import time
from dataset_package_values import builtin_format

LATE = ()

# The names this section defines; dataset_package re-exports them (dataset_package.<name> works).
__all__ = (
    'EXPORTS', 'FORMATS_BY_KIND', '_asking', 'map_kind', 'is_raster', 'dataset_kind', '_FORMAT_ALIASES',
    'native_format', '_WHY_NOT', 'format_menu', 'download_formats', '_iso', '_plain', '_walk',
    'geometry_summary', 'column_profile',
)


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
