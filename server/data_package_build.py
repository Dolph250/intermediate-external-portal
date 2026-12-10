"""The package: ZIP with GeoJSON + Shapefile, and building it.
Moved from data_package.py."""
import datetime as _dt
import io
import json
import os
import re
import sys
import zipfile
from data_package import INSTITUTION, PORTAL, WGS84_PRJ
from data_package_values import read_dataset, safe_name, tiff_band_names
from data_package_metadata import _public_meta, build_metadata, build_xlsx, metadata_text

LATE = ()

# The names this section defines; data_package re-exports them (data_package.<name> works).
__all__ = (
    '_KINDS', '_shp_fields', '_write_shapefile', '_api_lines', '_readme', 'build_zip',
    'build_unavailable', 'build',
)


# ------------------------------------------------------------------ zip (GeoJSON + Shapefile)
_KINDS = {"Point": "points", "MultiPoint": "multipoints", "LineString": "lines", "MultiLineString": "lines",
          "Polygon": "polygons", "MultiPolygon": "polygons"}


def _shp_fields(columns, rows):
    """Shapefile field names are at most 10 characters and must be unique."""
    names, fields = set(), []
    for i, col in enumerate(columns):
        base = re.sub(r"[^A-Za-z0-9_]", "_", str(col))[:10] or f"f{i}"
        name, n = base, 1
        while name.lower() in names:
            suffix = str(n)
            name, n = base[:10 - len(suffix)] + suffix, n + 1
        names.add(name.lower())
        values = [r[i] for r in rows if r[i] is not None]
        if values and all(isinstance(v, bool) for v in values):
            fields.append((name, "L", 1, 0))
        elif values and all(isinstance(v, int) and not isinstance(v, bool) for v in values):
            fields.append((name, "N", 18, 0))
        elif values and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in values):
            fields.append((name, "F", 19, 8))
        else:
            fields.append((name, "C", 254, 0))
    return fields


def _write_shapefile(zf, base, columns, rows, geoms):
    import shapefile

    class _Geo:
        def __init__(self, g):
            self.__geo_interface__ = g

    groups, nulls, unsupported = {}, [], 0
    for row, g in zip(rows, geoms):
        kind = _KINDS.get((g or {}).get("type"))
        if kind:
            groups.setdefault(kind, []).append((row, g))
        elif not g:
            nulls.append((row, None))          # kept, as an empty shape, so rows match the GeoJSON
        else:
            unsupported += 1                   # e.g. GeometryCollection: GeoJSON only
    real = groups
    if not real:
        return []
    real[next(iter(real))] += nulls
    shape_types = {"points": shapefile.POINT, "multipoints": shapefile.MULTIPOINT,
                   "lines": shapefile.POLYLINE, "polygons": shapefile.POLYGON}
    fields = _shp_fields(columns, rows)
    written = []
    for kind, items in real.items():
        name = base if len(real) == 1 else f"{base}_{kind}"
        shp, shx, dbf = io.BytesIO(), io.BytesIO(), io.BytesIO()
        w = shapefile.Writer(shp=shp, shx=shx, dbf=dbf, shapeType=shape_types[kind], encoding="utf-8")
        for f in fields:
            w.field(*f)
        for row, g in items:
            if g is None:
                w.null()
            else:
                w.shape(_Geo(g))
            rec = []
            for (fname, ftype, size, _), v in zip(fields, row):
                if v is None:
                    rec.append(None)
                elif ftype == "C":
                    rec.append(str(v)[:254])
                else:
                    rec.append(v)
            w.record(*rec)
        w.close()
        zf.writestr(f"shapefile/{name}.shp", shp.getvalue())
        zf.writestr(f"shapefile/{name}.shx", shx.getvalue())
        zf.writestr(f"shapefile/{name}.dbf", dbf.getvalue())
        zf.writestr(f"shapefile/{name}.prj", WGS84_PRJ)
        zf.writestr(f"shapefile/{name}.cpg", "UTF-8")
        written.append(f"{name}.shp ({len(items)} {kind})")
    if nulls:
        written.append(f"{len(nulls)} feature(s) without geometry are kept as empty shapes")
    if unsupported:
        written.append(f"{unsupported} feature(s) with a geometry collection are in the GeoJSON only")
    return written


def _api_lines(meta, request):
    """README section: how to read the same data from code with the request's token."""
    if not request or not request.get("token"):
        return []
    api = os.environ.get("ACCESS_PUBLIC_URL", "http://localhost:8030").rstrip("/")
    fqn = meta.get("_fqn")
    tok = request["token"]
    until = (_dt.datetime.fromtimestamp(request["expires"]).strftime("%d %B %Y")
             if request.get("expires") else "further notice")
    lines = ["", "## API access", "",
             f"Your access token (valid until **{until}**; keep it private, every call is logged):", "",
             f"    {tok}", ""]
    if meta.get("dataFormat") == "GeoTIFF":
        lines += ["This dataset is an image (raster), so it comes as the GeoTIFF above. The token opens the "
                  "data API (rows as JSON or CSV) for the tables and map layers of this request.", ""]
    else:
        lines += ["| What | URL |", "|---|---|",
                  f"| Rows as JSON (page by page) | `{api}/data/{fqn}?token={tok}&page=1&limit=100` |",
                  f"| Whole table as CSV | `{api}/data/{fqn}/download.csv?token={tok}` |", "",
                  "In Python:", "", "```python", "import requests, pandas as pd",
                  f'r = requests.get("{api}/data/{fqn}",',
                  f'                 params={{"token": "{tok}", "page": 1, "limit": 1000}})',
                  'df = pd.DataFrame(r.json()["data"])', "```", ""]
    lines += ["The token stops working if the Rwanda Space Agency revokes this access or when it expires."]
    return lines


def _readme(meta, files, request=None, notice=None):
    """README.md: what is in the zip, the API token, how to cite, terms."""
    access = meta.get("access") or {}
    granted = access.get("grantedTo") or "-"
    if access.get("institution"):
        granted += f" ({access['institution']})"
    out = [f"# {meta['title']}", "",
           f"{INSTITUTION} - {PORTAL}  ",
           f"Reference **{access.get('reference') or '-'}** - granted to {granted}", ""]
    if meta.get("description"):
        out += [meta["description"], ""]
    if notice:
        out += ["## Data not included yet", "", *notice, ""]
    out += ["## Files", "", "| File | Contents |", "|---|---|",
            *[f"| `{f}` | {d} |" for f, d in files],
            "| `metadata.json` | catalogue metadata: description, owners, columns, tags, citation |",
            "| `metadata.txt` | the same metadata as plain text |",
            "| `README.md` | this file |"]
    if meta.get("dataFormat") == "GeoTIFF":
        r = meta.get("raster") or {}
        facts = [("Projection", f"EPSG:{r['srid']}" if r.get("srid") else None),
                 ("Bands", r.get("bandCount")), ("Pixel type", r.get("pixelType")),
                 ("Pixel size", " x ".join(str(x) for x in r["pixelSize"]) if r.get("pixelSize") else None),
                 ("Tiles in the database", r.get("tileCount"))]
        facts = [(k, v) for k, v in facts if v not in (None, "")]
        if facts:
            out += ["", "## Image", "", *[f"- **{k}:** {v}" for k, v in facts]]
        if r.get("bands"):
            out += ["", "| Band | Name | Pixel type | No data |", "|---|---|---|---|",
                    *[f"| {b['band']} | {b.get('name') or '-'} | {b.get('pixelType') or '-'} | "
                      f"{'-' if b.get('noData') is None else b['noData']} |" for b in r["bands"]]]
        if facts or r.get("bands"):
            out += ["", "Open the `.tif` in QGIS, ArcGIS Pro or with Python (`rasterio`, `rioxarray`)."]
    out += _api_lines(meta, request)
    out += ["", "## How to cite", "", meta["citation"], "",
            "## Terms", "",
            "Cite the source; do not redistribute without permission from the Rwanda Space Agency; "
            "use the data only for the purpose stated in your request.", ""]
    return "\n".join(out)


def build_zip(data, meta, request=None):
    """One zip per dataset: the data, metadata.json and README.md (with API access).
       table without geometry -> <name>.xlsx (Data + Metadata sheets)
       map layer              -> <name>.geojson + shapefile/
       raster / imagery       -> <name>.tif (GeoTIFF)"""
    base = safe_name(meta.get("name") or "dataset")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        if data.get("raster"):
            rs = data["raster"]
            ext = rs.get("ext") or ".tif"
            meta = dict(meta, dataFormat="GeoTIFF" if ext in (".tif", ".tiff") else ext.lstrip(".").upper(),
                        raster=rs.get("info") or {})
            if ext in (".tif", ".tiff"):
                meta["dataFormat"] = "GeoTIFF"
            if rs.get("path"):
                zf.write(rs["path"], f"{base}{ext}")
                files = [(f"{base}{ext}", "the image, as stored by the Rwanda Space Agency")]
            elif rs.get("bytes"):
                names = {b["band"]: b["name"] for b in (rs.get("info") or {}).get("bands") or [] if b.get("name")}
                zf.writestr(f"{base}{ext}", tiff_band_names(rs["bytes"], names))
                files = [(f"{base}{ext}", "the image as one GeoTIFF (all tiles merged, original projection)")]
            else:
                for i, t in enumerate(rs["tiles"], 1):
                    zf.writestr(f"tiles/{base}_{i:04d}.tif", t)
                files = [(f"tiles/{base}_0001.tif ...", f"the image as {len(rs['tiles'])} GeoTIFF tiles "
                          "(they could not be merged; in QGIS: Raster > Miscellaneous > Build Virtual Raster)")]
        else:
            cols, rows, geoms = data["columns"], data["rows"], data["geometries"]
            if geoms is not None:
                meta = dict(meta, dataFormat="GeoJSON + Shapefile", coordinateSystem="EPSG:4326 (WGS 84)",
                            featureCount=len(rows), geometryTypes=sorted({g["type"] for g in geoms if g}))
                fc = {"type": "FeatureCollection", "name": base,
                      "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}},
                      "features": [{"type": "Feature", "properties": dict(zip(cols, r)), "geometry": g}
                                   for r, g in zip(rows, geoms)]}
                zf.writestr(f"{base}.geojson", json.dumps(fc, ensure_ascii=False, default=str))
                try:
                    shp_note = _write_shapefile(zf, base, cols, rows, geoms)
                except Exception as e:                # GeoJSON is still delivered
                    print(f"[package] {base}: shapefile skipped ({type(e).__name__}: {e})", file=sys.stderr)
                    shp_note = ["not included this time (the layer could not be converted); use the GeoJSON"]
                files = [(f"{base}.geojson", f"all {len(rows)} features with their attributes (WGS 84, EPSG:4326)"),
                         ("shapefile/", "the same features as an ESRI Shapefile: " + "; ".join(shp_note)
                          + ". Field names are cut to 10 characters; full names are in the GeoJSON")]
            else:
                meta = dict(meta, dataFormat="Excel", rowCount=len(rows))
                zf.writestr(f"{base}.xlsx", build_xlsx(data, meta))
                files = [(f"{base}.xlsx", f"{len(rows)} rows: sheet *Data* (the rows) and sheet *Metadata*")]
        zf.writestr("metadata.json", json.dumps(_public_meta(meta), indent=2, ensure_ascii=False, default=str))
        zf.writestr("metadata.txt", metadata_text(meta))
        zf.writestr("README.md", _readme(meta, files, request))
    return buf.getvalue()


def build_unavailable(table, *, title, url, request=None, fqn=None):
    """When the data can't be read (source offline, layer not linked yet): a zip with the
    metadata, the API token and a note, so the download never ends on an error page."""
    if table:
        import access_api as A
        table = A.without_hidden(table)
    meta = build_metadata(table or {"name": (fqn or "dataset").split(".")[-1], "fullyQualifiedName": fqn},
                          title=title, url=url, request=request)
    meta["dataIncluded"] = False
    base = safe_name(meta.get("name") or "dataset")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("metadata.json", json.dumps(_public_meta(meta), indent=2, ensure_ascii=False, default=str))
        zf.writestr("metadata.txt", metadata_text(meta))
        zf.writestr("README.md", _readme(meta, [], request, notice=[
            "The data of this dataset could not be read from its source when this file was made. "
            "The Rwanda Space Agency team has been told. Download it again later from **My data access** "
            "on the portal; your access stays valid until the date in `metadata.json`."]))
    return f"{base}.zip", "application/zip", buf.getvalue()


# ------------------------------------------------------------------ entry point
def build(table, *, title, url, request=None):
    """Returns (filename, media_type, bytes): always a zip with the data, metadata.json and README.md."""
    data = read_dataset(table)
    # Sensitive columns (PII.Sensitive, ...) never go into a package: not in the rows, not in the metadata
    import access_api as A
    hide = A.hidden_columns(table)
    if hide:
        keep = [i for i, c in enumerate(data["columns"]) if c not in hide]
        data = dict(data, columns=[data["columns"][i] for i in keep],
                    rows=[[r[i] for i in keep] for r in data["rows"]])
        table = A.without_hidden(table)
    meta = build_metadata(table, title=title, url=url, request=request)
    base = safe_name(table.get("name") or "dataset")
    return f"{base}.zip", "application/zip", build_zip(data, meta, request)
