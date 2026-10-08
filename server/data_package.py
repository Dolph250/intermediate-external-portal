"""
data_package.py - builds the file a requester downloads once a data request is approved.

    every dataset           ->  <name>.zip    metadata.json + README.txt (with the API token)
    table without geometry  ->    + <name>.xlsx   sheet "Data"  + sheet "Metadata"
    layer with geometry     ->    + <name>.geojson
                                              <name>.shp/.shx/.dbf/.prj/.cpg  (one set per geometry kind)
                                              metadata.json
                                              README.txt

Everything is built in memory from the same sources access_api.py already reads
(PostGIS gisdb, the exported layer files, or ArcGIS Online), so nothing is stored
on disk. Coordinates are delivered in WGS 84 (EPSG:4326).

Needs:  pip install openpyxl pyshp
"""
import datetime as _dt
import decimal
import gzip
import html
import io
import json
import sys
import os
import re
import time
import zipfile

MAX_ROWS = int(os.environ.get("PACKAGE_MAX_ROWS", "200000"))
INSTITUTION = "Rwanda Space Agency"
PORTAL = "Geospatial Data Portal"
WGS84_PRJ = ('GEOGCS["GCS_WGS_1984",DATUM["D_WGS_1984",SPHEROID["WGS_1984",6378137.0,298.257223563]],'
             'PRIMEM["Greenwich",0.0],UNIT["Degree",0.0174532925199433]]')


class PackageError(Exception):
    """A problem the requester or admin should read (missing source, unsupported type)."""


# ------------------------------------------------------------------ values
def _plain(v):
    """Database values -> JSON/Excel/DBF friendly values."""
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    if isinstance(v, decimal.Decimal):
        return float(v)
    if isinstance(v, (_dt.datetime, _dt.date, _dt.time)):
        return v.isoformat()
    if isinstance(v, (bytes, memoryview)):
        return None
    if isinstance(v, (list, dict)):
        return json.dumps(v, default=str)
    return str(v)


def _strip_html(text):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", text or ""))).strip()


def safe_name(name):
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", name).strip("._") or "dataset"


# ------------------------------------------------------------------ reading
def read_dataset(table):
    """Return {"columns": [...], "rows": [[...]], "geometries": [geojson|None] or None}.
    `geometries` is None for tables without a geometry column."""
    import access_api as A
    item = (table.get("extension") or {}).get("agolItemId")
    if item:
        return _read_agol(A, item)
    if os.environ.get("PG_ENABLED", "1") == "0":
        return _read_export(A, table["name"])
    fqn = table.get("fullyQualifiedName")
    if not A.is_postgres(fqn):
        raise PackageError(A.where_text(fqn, A.schema_of(fqn), table["name"]))
    return _read_postgis(A, table["name"], A.schema_of(table.get("fullyQualifiedName")),
                         table.get("fullyQualifiedName"))


def _read_postgis(A, name, schema="public", fqn=None):
    if not A.pg_target(fqn)["password"]:
        raise PackageError("PG_PASSWORD is not set on the data service.")
    try:
        conn = A.pg_connect(fqn)      # psycopg2, or pg8000 where Windows blocks psycopg2's DLL
    except Exception as e:
        pg = A.pg_target(fqn)
        raise PackageError(f'could not connect to database "{pg["dbname"]}" on {pg["host"]}:{pg["port"]} as '
                           f'{pg["user"]}: {type(e).__name__}: {getattr(e, "detail", e)}')
    try:
        cur = conn.cursor()
        cur.execute("SET statement_timeout = 120000")
        cur.execute("""SELECT column_name, udt_name FROM information_schema.columns
                       WHERE table_schema=%s AND table_name=%s ORDER BY ordinal_position""", (schema, name))
        info = cur.fetchall()
        if not info:                  # missing, or this login may not read it
            raise PackageError(A.diagnose(conn, fqn, schema, name))
        cols = [c for c, t in info if t not in ("geometry", "geography")]
        geom = next((c for c, t in info if t in ("geometry", "geography")), None)
        select = ", ".join(f'"{c}"' for c in cols) or "NULL"
        src = f'FROM "{schema}"."{name}" LIMIT %s'
        out = None
        if geom:
            g = f'"{geom}"::geometry'
            # 1) as WGS 84; 2) as stored (unknown or odd projection); 3) attributes only
            for expr in (f"ST_AsGeoJSON(CASE WHEN ST_SRID({g}) IN (0, 4326) THEN {g} "
                         f"ELSE ST_Transform({g}, 4326) END, 7)", f"ST_AsGeoJSON({g}, 7)"):
                try:
                    cur.execute(f"SELECT {select}, {expr} {src}", (MAX_ROWS,))
                    out = cur.fetchall()
                    break
                except Exception as e:
                    print(f"[package] {schema}.{name}: geometry read failed ({type(e).__name__}: {e}); "
                          "trying another way", file=sys.stderr)
            if out is None:
                geom = None
        if out is None:
            cur.execute(f"SELECT {select} {src}", (MAX_ROWS,))
            out = cur.fetchall()
    except PackageError:
        raise
    except Exception as e:
        raise PackageError(f"reading {schema}.{name} failed: {type(e).__name__}: {e}")
    finally:
        conn.close()
    if geom:
        return {"columns": cols, "rows": [[_plain(v) for v in r[:-1]] for r in out],
                "geometries": [_geo(r[-1]) for r in out]}
    return {"columns": cols, "rows": [[_plain(v) for v in r] for r in out], "geometries": None}


def _geo(v):
    if not v:
        return None
    if isinstance(v, dict):
        return v
    try:
        return json.loads(v)
    except (TypeError, ValueError):
        return None


def _read_export(A, name):
    path = A._export_dir() / f"{name}.geojson.gz"
    if not path.exists():
        raise PackageError(f"{name} has not been exported to this server yet (export_layers.py).")
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        feats = json.load(fh).get("features", [])[:MAX_ROWS]
    return _from_features(feats)


def _read_agol(A, item_id):
    import requests
    token = os.environ.get("AGOL_TOKEN")
    if not token:
        if not (A.AGOL_USER and A.AGOL_PASSWORD):
            raise PackageError("ArcGIS credentials are not set on the data service.")
        token = requests.post(f"{A.AGOL}/sharing/rest/generateToken", timeout=30, data={
            "username": A.AGOL_USER, "password": A.AGOL_PASSWORD, "referer": A.AGOL,
            "expiration": 60, "f": "json"}).json().get("token")
    meta = requests.get(f"{A.AGOL}/sharing/rest/content/items/{item_id}", timeout=30,
                        params={"f": "json", "token": token}).json()
    url = meta.get("url")
    if not url:
        raise PackageError("That ArcGIS item has no service URL.")
    feats, offset = [], 0
    while len(feats) < MAX_ROWS:
        page = requests.get(f"{url}/0/query", timeout=120, params={
            "where": "1=1", "outFields": "*", "returnGeometry": "true", "outSR": 4326,
            "resultOffset": offset, "resultRecordCount": 2000, "f": "geojson", "token": token}).json()
        batch = page.get("features") or []
        feats += batch
        offset += len(batch)
        if not batch or not (page.get("exceededTransferLimit") or page.get("properties", {}).get("exceededTransferLimit")):
            break
    return _from_features(feats[:MAX_ROWS])


def _from_features(feats):
    cols = []
    for f in feats[:500]:
        cols += [k for k in (f.get("properties") or {}) if k not in cols]
    rows = [[_plain((f.get("properties") or {}).get(c)) for c in cols] for f in feats]
    geoms = [f.get("geometry") for f in feats]
    return {"columns": cols, "rows": rows,
            "geometries": geoms if any(geoms) else None}


# ------------------------------------------------------------------ metadata
def build_metadata(table, *, title, url, request=None):
    """Everything the catalogue knows about the dataset, plus how to cite it."""
    tags = [t.get("tagFQN", "") for t in table.get("tags") or []]
    now = _dt.date.today()
    updated = table.get("updatedAt")
    year = _dt.datetime.fromtimestamp(updated / 1000).year if updated else now.year
    data_type = next((t.split(".", 1)[1] for t in tags if t.startswith("DataType.")), None)
    label = {"Point": "Geospatial data set; point features", "Line": "Geospatial data set; line features",
             "Polygon": "Geospatial data set; polygon features", "Raster": "Raster data set"}.get(data_type, "Data set")
    service = table.get("service") or {}
    meta = {
        "title": title,
        "name": table.get("name"),
        "identifier": table.get("fullyQualifiedName"),
        "description": _strip_html(table.get("description")),
        "theme": next((t.split(".", 1)[1] for t in tags if t.startswith("Theme.")), "Other"),
        "dataType": data_type,
        "tier": next((t.split(".", 1)[1] for t in tags if t.startswith("Tier.")), None),
        "tags": [t for t in tags if not t.startswith(("Theme.", "Tier.", "DataType."))],
        "owners": [o.get("displayName") or o.get("name") for o in table.get("owners") or []],
        "sourceSystem": service.get("displayName") or service.get("name"),
        "lastUpdated": _dt.datetime.fromtimestamp(updated / 1000).isoformat(timespec="seconds") if updated else None,
        "columns": [{"name": c.get("name"), "type": c.get("dataTypeDisplay") or c.get("dataType"),
                     "description": _strip_html(c.get("description"))} for c in table.get("columns") or []],
        "customProperties": table.get("extension") or {},
        "publisher": INSTITUTION,
        "portal": PORTAL,
        "datasetUrl": url,
        "citation": (f"{INSTITUTION}. ({year}). {title} [{label}]. {PORTAL}. "
                     f"Retrieved {now.strftime('%B')} {now.day}, {now.year}, from {url}"),
        "packagedAt": _dt.datetime.now().isoformat(timespec="seconds"),
    }
    if request:
        meta["access"] = {
            "reference": request.get("group") or request.get("id"),
            "grantedTo": request.get("name"),
            "institution": request.get("organisation"),
            "validUntil": (_dt.datetime.fromtimestamp(request["expires"]).date().isoformat()
                           if request.get("expires") else None),
            "terms": "Cite the source. Do not redistribute without permission from the Rwanda Space Agency.",
        }
    return meta


# ------------------------------------------------------------------ Excel
def build_xlsx(data, meta):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = "Data"
    head = Font(bold=True, color="FFFFFF")
    fill = PatternFill("solid", fgColor="0B3C5D")
    ws.append(data["columns"])
    for c in ws[1]:
        c.font, c.fill = head, fill
    for r in data["rows"]:
        ws.append([v[:32000] if isinstance(v, str) else v for v in r])
    ws.freeze_panes = "A2"
    for i, col in enumerate(data["columns"], 1):
        ws.column_dimensions[get_column_letter(i)].width = min(max(len(str(col)) + 4, 12), 40)

    m = wb.create_sheet("Metadata")
    m.column_dimensions["A"].width = 22
    m.column_dimensions["B"].width = 90
    m.append(["Field", "Value"])
    for c in m[1]:
        c.font, c.fill = head, fill
    simple = {k: v for k, v in meta.items() if k not in ("columns", "customProperties", "access")}
    simple["rowCount"] = len(data["rows"])
    for k, v in simple.items():
        m.append([k, ", ".join(map(str, v)) if isinstance(v, list) else ("" if v is None else str(v))])
    for k, v in (meta.get("customProperties") or {}).items():
        m.append([f"property: {k}", json.dumps(v) if isinstance(v, (dict, list)) else str(v)])
    for k, v in (meta.get("access") or {}).items():
        m.append([f"access: {k}", "" if v is None else str(v)])
    m.append([])
    m.append(["Column", "Type", "Description"])
    for c in m[m.max_row]:
        c.font, c.fill = head, fill
    m.column_dimensions["C"].width = 70
    for c in meta.get("columns") or []:
        m.append([c["name"], c["type"], c["description"]])
    for row in m.iter_rows(min_col=2, max_col=3):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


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
    fqn = meta.get("identifier")
    tok = request["token"]
    until = (_dt.datetime.fromtimestamp(request["expires"]).strftime("%d %B %Y")
             if request.get("expires") else "further notice")
    return [
        "",
        "API ACCESS",
        "----------",
        f"Your access token (valid until {until}; keep it private, every call is logged):",
        f"  {tok}",
        "",
        "Rows as JSON (page by page):",
        f"  {api}/data/{fqn}?token={tok}&page=1&limit=100",
        "Whole table as CSV:",
        f"  {api}/data/{fqn}/download.csv?token={tok}",
        "",
        "In Python:",
        "  import requests, pandas as pd",
        f"  r = requests.get(\"{api}/data/{fqn}\",",
        f"                   params={{\"token\": \"{tok}\", \"page\": 1, \"limit\": 1000}})",
        "  df = pd.DataFrame(r.json()[\"data\"])",
        "",
        "The token stops working if the Rwanda Space Agency revokes this access or when it expires.",
    ]


def build_zip(data, meta, request=None):
    """One zip per dataset: the data, metadata.json and README.txt (with API access).
       table without geometry -> <name>.xlsx (Data + Metadata sheets)
       map layer              -> <name>.geojson + shapefile/"""
    base = safe_name(meta.get("name") or "dataset")
    cols, rows, geoms = data["columns"], data["rows"], data["geometries"]
    spatial = geoms is not None
    if spatial:
        meta = dict(meta, coordinateSystem="EPSG:4326 (WGS 84)", featureCount=len(rows),
                    geometryTypes=sorted({g["type"] for g in geoms if g}))
    else:
        meta = dict(meta, rowCount=len(rows))
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        if spatial:
            fc = {"type": "FeatureCollection", "name": base,
                  "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}},
                  "features": [{"type": "Feature", "properties": dict(zip(cols, r)), "geometry": g}
                               for r, g in zip(rows, geoms)]}
            zf.writestr(f"{base}.geojson", json.dumps(fc, ensure_ascii=False, default=str))
            try:
                shp_note = _write_shapefile(zf, base, cols, rows, geoms)
            except Exception as e:                # GeoJSON is still delivered
                print(f"[package] {base}: shapefile skipped ({type(e).__name__}: {e})", file=sys.stderr)
                shp_note = ["(not included this time: the layer could not be converted; use the GeoJSON)"]
            files = [f"{base}.geojson      all {len(rows)} features with their attributes (WGS 84, EPSG:4326)",
                     "shapefile/           the same features as an ESRI Shapefile:",
                     *[f"                     {s}" for s in shp_note],
                     "                     (Shapefile field names are cut to 10 characters; full names are in the GeoJSON)"]
        else:
            zf.writestr(f"{base}.xlsx", build_xlsx(data, meta))
            files = [f"{base}.xlsx         {len(rows)} rows: sheet Data (the rows) and sheet Metadata"]
        zf.writestr("metadata.json", json.dumps(meta, indent=2, ensure_ascii=False, default=str))
        access = meta.get("access") or {}
        zf.writestr("README.txt", "\r\n".join([
            f"{meta['title']}",
            f"{INSTITUTION} - {PORTAL}",
            f"Reference {access.get('reference') or '-'} - granted to {access.get('grantedTo') or '-'}"
            + (f" ({access['institution']})" if access.get("institution") else ""),
            "",
            "FILES",
            "-----",
            *files,
            "metadata.json        catalogue metadata: description, owners, columns, tags, citation",
            "README.txt           this file",
            *_api_lines(meta, request),
            "",
            "HOW TO CITE",
            "-----------",
            meta["citation"],
            "",
            "TERMS",
            "-----",
            "Cite the source; do not redistribute without permission from the Rwanda Space Agency;",
            "use the data only for the purpose stated in your request.",
        ]))
    return buf.getvalue()


def build_unavailable(table, *, title, url, request=None, fqn=None):
    """When the rows can't be read (source offline, layer not linked yet): a zip with the
    metadata, the API token and a note, so the download never ends on an error page."""
    meta = build_metadata(table or {"name": (fqn or "dataset").split(".")[-1], "fullyQualifiedName": fqn},
                          title=title, url=url, request=request)
    meta["dataIncluded"] = False
    base = safe_name(meta.get("name") or "dataset")
    access = meta.get("access") or {}
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("metadata.json", json.dumps(meta, indent=2, ensure_ascii=False, default=str))
        zf.writestr("README.txt", "\r\n".join([
            f"{meta['title']}",
            f"{INSTITUTION} - {PORTAL}",
            f"Reference {access.get('reference') or '-'} - granted to {access.get('grantedTo') or '-'}",
            "",
            "DATA NOT INCLUDED YET",
            "---------------------",
            "The rows of this dataset could not be read from their source when this file was made.",
            "The Rwanda Space Agency team has been told. Download it again later from the same link",
            "(or from My data access on the portal); your access stays valid until the date below.",
            "",
            "FILES",
            "-----",
            "metadata.json        catalogue metadata: description, owners, columns, tags, citation",
            "README.txt           this file",
            *_api_lines(meta, request),
            "",
            "HOW TO CITE",
            "-----------",
            meta["citation"],
        ]))
    return f"{base}.zip", "application/zip", buf.getvalue()


# ------------------------------------------------------------------ entry point
def build(table, *, title, url, request=None):
    """Returns (filename, media_type, bytes): always a zip with the data, metadata.json and README.txt."""
    data = read_dataset(table)
    meta = build_metadata(table, title=title, url=url, request=request)
    base = safe_name(table.get("name") or "dataset")
    return f"{base}.zip", "application/zip", build_zip(data, meta, request)
