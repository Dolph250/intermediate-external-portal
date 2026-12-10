"""Geometry for the map and GeoJSON, previews and CSV / GeoJSON downloads.
Moved from access_api.py."""
import arcgis_sources
import csv
import io
import json
import math
import os
import re
import requests
import sys
from fastapi import HTTPException, Query
from fastapi.responses import Response, StreamingResponse
from access_api import MAX_ROWS, PG, _open_layer, app
from access_pg import is_postgres, pg_connect, where_text
from access_store import find_token, log_use, token_covers
from access_catalogue import drop_columns, hidden_columns, om_table
from access_read import _export_dir, gzip, read_agol, read_postgis, schema_of

# Defined further down access_api.py (or in a later section); access_api fills these in
# (see _wire there), so they are the same objects access_api itself uses.
LATE = ('dataset_package',)
dataset_package = None

# The names this section defines; access_api re-exports them (access_api.<name> works).
__all__ = (
    'GEOM_NAMES', '_geo_cache', '_round', '_position_ok', '_clean_coords', '_clean_geometry',
    '_shape_features', '_exported_features', '_postgis_features', '_arc_json', '_agol_features',
    'read_geojson', 'fetch', '_fetch_raw', 'data', 'preview', 'download', 'download_geojson',
)


# ---------------------------------------------------------- geometry (map + GeoJSON)
# The rows above leave geometry out. These helpers return features WITH geometry, in
# EPSG:4326, for the public portal's map ("Visualize") and the GeoJSON download.
GEOM_NAMES = {"geom", "geometry", "the_geom", "shape", "wkb_geometry", "geog"}
_geo_cache = {}


def _round(coords, nd):
    if coords and isinstance(coords[0], (int, float)):
        return [round(c, nd) for c in coords]
    return [_round(c, nd) for c in coords]


def _position_ok(p):
    return (isinstance(p, (list, tuple)) and len(p) >= 2
            and all(isinstance(v, (int, float)) and math.isfinite(v) for v in p[:2]))


def _clean_coords(c):
    """Coordinates without empty parts or positions that are not two finite numbers
    (ArcGIS sends empty points as [] or NaN): None when nothing is left."""
    if _position_ok(c):
        return c
    if not isinstance(c, (list, tuple)) or not c or isinstance(c[0], (int, float)) or c[0] is None:
        return None
    kept = [x for x in (_clean_coords(y) for y in c) if x is not None]
    return kept or None


def _clean_geometry(g):
    if not isinstance(g, dict):
        return None
    if g.get("type") == "GeometryCollection":
        parts = [x for x in (_clean_geometry(y) for y in g.get("geometries") or []) if x]
        return {"type": "GeometryCollection", "geometries": parts} if parts else None
    c = _clean_coords(g.get("coordinates"))
    return {"type": g.get("type"), "coordinates": c} if c is not None else None


def _shape_features(feats, round_to=None, fields=None):
    out = []
    for f in feats:
        g = _clean_geometry(f.get("geometry"))
        if not g:
            continue
        if round_to is not None and g.get("coordinates") is not None:
            g = {"type": g["type"], "coordinates": _round(g["coordinates"], round_to)}
        props = f.get("properties") or {}
        if fields is not None:
            props = {k: props.get(k) for k in fields}
        out.append({"type": "Feature", "geometry": g, "properties": props})
    return out


def _exported_features(table_name):
    path = _export_dir() / f"{table_name}.geojson.gz"
    if not path.exists():
        return None
    mtime = path.stat().st_mtime
    hit = _geo_cache.get(table_name)
    if not hit or hit[0] != mtime:
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            feats = json.load(fh).get("features", [])
        if len(_geo_cache) >= 4:
            _geo_cache.pop(next(iter(_geo_cache)))
        hit = _geo_cache[table_name] = (mtime, feats)
    return hit[1]


def _postgis_features(table_name, limit, fqn=None):
    # the table's own database and schema (service.database.schema.table), like the rows and
    # the internal map; before, the default database (PG_DB) was always used
    conn = pg_connect(fqn)       # read-only; psycopg2 or pg8000 (pgdb.py)
    schema = schema_of(fqn) if fqn else "public"
    cur = conn.cursor()
    try:
        cur.execute("SET statement_timeout = 30000")
        cur.execute("""SELECT column_name, udt_name FROM information_schema.columns
                       WHERE table_schema=%s AND table_name=%s ORDER BY ordinal_position""",
                    (schema, table_name))
        cols = cur.fetchall()
        geo = next((c for c, t in cols if t in ("geometry", "geography")), None)
        if not geo:
            raise HTTPException(404, f"{table_name} has no geometry column to map.")
        attrs = [c for c, t in cols if t not in ("geometry", "geography")]
        g = f'"{geo}"::geometry'
        quoted = ", ".join(f'"{c}"' for c in attrs)
        cur.execute(
            f"SELECT ST_AsGeoJSON(CASE WHEN ST_SRID({g}) IN (0, 4326) THEN {g} "
            f"ELSE ST_Transform({g}, 4326) END, 6){', ' + quoted if quoted else ''} "
            f'FROM "{schema}"."{table_name}" WHERE "{geo}" IS NOT NULL LIMIT %s', (limit,))
        feats = [{"type": "Feature", "geometry": json.loads(r[0]) if r[0] else None,
                  "properties": dict(zip(attrs, r[1:]))} for r in cur.fetchall()]
        cur.execute(f'SELECT count(*) FROM "{schema}"."{table_name}" WHERE "{geo}" IS NOT NULL')
        total = cur.fetchone()[0]
    finally:
        cur.close()
        conn.close()
    return feats, total


def _arc_json(src, url, timeout, headers, **params):
    """One ArcGIS answer as JSON, or an error in words (ArcGIS sometimes answers with an HTML page
    - a sign-in page, a gateway timeout - which used to surface as "Expecting value: line 1 ...")."""
    try:
        r = requests.get(url, timeout=timeout, headers=headers, params=params)
    except requests.Timeout:
        raise HTTPException(504, f"{src.label} did not answer within {timeout} s. Try again, or download fewer features.")
    except requests.RequestException as e:
        raise HTTPException(502, f"{src.label} could not be reached from this server ({type(e).__name__}). "
                                 "Check the server's internet access to it.")
    try:
        j = r.json()
    except ValueError:
        text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", r.text or ""))[:160].strip()
        raise HTTPException(502, f"{src.label} answered HTTP {r.status_code} without data"
                                 f"{': ' + text if text else ''}. If this keeps happening, check "
                                 f"{'GEOHUB_ARCGIS_USER / GEOHUB_ARCGIS_PASSWORD' if 'geohub' in src.label.lower() else 'AGOL_USER / AGOL_PASSWORD'} in .env.")
    if isinstance(j, dict) and j.get("error"):
        raise HTTPException(502, f"{src.label}: {j['error'].get('message')}")
    return j


def _agol_features(table, limit, simplify=0.0):
    """Up to `limit` features of an ArcGIS layer and the layer's total count. Read page by page,
    several pages at once; a page ArcGIS cannot answer ("Unable to complete operation", time-out)
    is split until it works (arcgis_pages.py), so large layers download in full.
    simplify: generalise the geometry by this many degrees (map previews only)."""
    import arcgis_pages
    src, token, url = _open_layer(table)
    h = arcgis_sources.headers(src)
    count = _arc_json(src, f"{url}/query", 60, h, where="1=1", returnCountOnly="true", f="json", token=token)
    total = int(count.get("count") or 0)
    info = _arc_json(src, url, 30, h, f="json", token=token)
    page = arcgis_pages.page_size(info)
    want = min(limit, total) if total else limit
    pager = arcgis_pages.Pager(lambda p: _arc_json(src, f"{url}/query", 180, h, token=token, **p),
                               {"where": "1=1", "outFields": "*", "returnGeometry": "true", "outSR": 4326,
                                "geometryPrecision": 6}, simplify)
    feats = pager.all(0, want, page) if total else pager.until_short(0, want, page)
    if pager.skipped:
        print(f"[data] {table.get('name')}: {pager.skipped} feature(s) ArcGIS could not send were left out", file=sys.stderr)
    return feats[:limit], total or len(feats)


def read_geojson(table, limit, round_to=None, fields=None, simplify=0.0):
    """Features with geometry for one catalogued table: (features, total).

    Order of sources: ArcGIS item (extension.agolItemId), then the exported layer file
    (MAP_DATA_DIR/<table>.geojson.gz, the same files as the internal map), then PostGIS.
    """
    item = (table.get("extension") or {}).get("agolItemId")
    if item:
        feats, total = _agol_features(table, limit, simplify) if simplify else _agol_features(table, limit)
    else:
        exported = _exported_features(table["name"])
        if exported is not None:
            feats, total = exported[:limit], len(exported)
        elif os.environ.get("PG_ENABLED", "1") != "0" and PG["password"]:
            feats, total = _postgis_features(table["name"], limit, table.get("fullyQualifiedName"))
        else:
            raise HTTPException(503, f"The map layer of {table['name']} is not available on this server yet. "
                                     "Ask a GeoHub admin to export it (export_layers.py).")
    hide = hidden_columns(table)
    if hide:
        fields = [f for f in (fields if fields is not None else
                              {k for f in feats[:500] for k in (f.get("properties") or {})}) if f not in hide]
    return _shape_features(feats, round_to, fields), total


def fetch(fqn, limit, offset):
    """Rows of a catalogued table, without its Sensitive columns: (columns, rows, total)."""
    table = om_table(fqn)
    cols, rows, total = _fetch_raw(table, fqn, limit, offset)
    cols, rows = drop_columns(cols, rows, hidden_columns(table))
    return cols, rows, total


def _fetch_raw(table, fqn, limit, offset):
    item = (table.get("extension") or {}).get("agolItemId")
    if item:
        return read_agol(table, limit, offset)
    full = table.get("fullyQualifiedName") or fqn
    if not is_postgres(full):
        print(f"[data] {where_text(full, schema_of(full), table['name'])}", file=sys.stderr)
        raise HTTPException(404, f"{table['name']} can't be read through this service yet.")
    return read_postgis(table["name"], limit, offset, schema_of(full), full)


@app.get("/data/{fqn}")
def data(fqn: str, token: str = Query(...), page: int = 1, limit: int = 100):
    db, req = find_token(token)
    allowed = req.get("datasets") or [req["dataset"]]
    if fqn not in allowed:
        raise HTTPException(403, f"That token is for {', '.join(allowed)}, not {fqn}.")
    limit = max(1, min(limit, 1000))
    offset = (max(page, 1) - 1) * limit
    if dataset_package.is_raster(om_table(fqn)):
        raise HTTPException(409, "This dataset is an image (raster): it has no rows. "
                                 f"Download it as GeoTIFF: /data/{fqn}/download/geotiff?token=...")
    cols, rows, total = fetch(fqn, limit, offset)
    log_use(db, req, f"/data/{fqn}", len(rows))
    return {"data": [dict(zip(cols, r)) for r in rows],
            "pagination": {"page": page, "limit": limit, "total": total,
                           "pages": (total + limit - 1) // limit}}


@app.get("/data/{fqn}/preview")
def preview(fqn: str, token: str = Query(...)):
    return data(fqn, token=token, page=1, limit=10)


@app.get("/data/{fqn}/download.csv")
def download(fqn: str, token: str = Query(...)):
    db, req = find_token(token)
    allowed = req.get("datasets") or [req["dataset"]]
    if fqn not in allowed:
        raise HTTPException(403, f"That token is for {', '.join(allowed)}, not {fqn}.")
    cols, rows, total = fetch(fqn, MAX_ROWS, 0)
    log_use(db, req, f"/data/{fqn}/download.csv", len(rows))

    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(cols)
    w.writerows(rows)
    buf.seek(0)
    name = fqn.split(".")[-1]
    return StreamingResponse(
        iter([buf.getvalue()]), media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{name}.csv"'})


@app.get("/data/{fqn}/download.geojson")
def download_geojson(fqn: str, token: str = Query(...)):
    """The layer with its geometry, for GIS software (QGIS, ArcGIS Pro, geopandas)."""
    db, req = find_token(token)
    token_covers(req, fqn)
    feats, total = read_geojson(om_table(fqn), MAX_ROWS)
    log_use(db, req, f"/data/{fqn}/download.geojson", len(feats))
    body = json.dumps({"type": "FeatureCollection", "features": feats}, default=str)
    name = fqn.split(".")[-1]
    return Response(body, media_type="application/geo+json",
                    headers={"Content-Disposition": f'attachment; filename="{name}.geojson"'})
