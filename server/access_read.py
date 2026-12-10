"""Reading a dataset's rows: exported layers, PostGIS tables and ArcGIS layers.
Moved from access_api.py."""
import arcgis_sources
import json
import os
import re
import requests
import sys
from fastapi import HTTPException
from pathlib import Path
from access_api import _open_layer
from access_pg import diagnose, pg_connect

LATE = ()


# ------------------------------------------------------------------- data
# ------------------------------------------------------------------ exported layers
# When this server can't reach PostGIS (PG_ENABLED=0), rows come from the layer
# files that export_layers.py produced for the map (MAP_DATA_DIR/<table>.geojson.gz).
# Each feature's properties are the table's columns; geometry is left out, as for
# PostGIS rows. Files are re-read automatically when a newer export is uploaded.
import gzip
import threading

# The names this section defines; access_api re-exports them (access_api.<name> works).
__all__ = (
    'gzip', 'threading', '_export_cache', '_export_lock', '_export_dir', 'read_exported', 'schema_of',
    'read_postgis', 'column_map', 'read_agol',
)

_export_cache = {}
_export_lock = threading.Lock()


def _export_dir():
    return Path(os.path.expanduser(os.environ.get("MAP_DATA_DIR", "~/geohub_data/layers")))


def read_exported(table_name, limit, offset):
    path = _export_dir() / f"{table_name}.geojson.gz"
    if not path.exists():
        raise HTTPException(503, f"The rows of {table_name} are not available on this server yet. "
                                 "Ask a GeoHub admin to export the table (export_layers.py) "
                                 "and upload it with the map layers.")
    mtime = path.stat().st_mtime
    with _export_lock:
        hit = _export_cache.get(table_name)
    if not hit or hit[0] != mtime:
        with gzip.open(path, "rt", encoding="utf-8") as fh:
            props = [f.get("properties") or {} for f in json.load(fh).get("features", [])]
        cols = []
        for row in props[:200]:                      # column order from the first rows
            cols += [k for k in row if k not in cols]
        hit = (mtime, cols, props)
        with _export_lock:
            if len(_export_cache) >= 6:
                _export_cache.pop(next(iter(_export_cache)))
            _export_cache[table_name] = hit
    _, cols, props = hit
    page = props[offset:offset + limit]
    return cols, [[r.get(c) for c in cols] for r in page], len(props)


def schema_of(fqn):
    """service.database.schema.table -> schema (public when the name is short)."""
    parts = (fqn or "").split(".")
    return parts[-2] if len(parts) >= 4 else "public"


def read_postgis(table_name, limit, offset, schema="public", fqn=None):
    if os.environ.get("PG_ENABLED", "1") == "0":
        return read_exported(table_name, limit, offset)
    conn = pg_connect(fqn)
    try:
        cur = conn.cursor()
        if True:
            cur.execute("SET statement_timeout = 30000")
            cur.execute("""SELECT column_name FROM information_schema.columns
                           WHERE table_schema=%s AND table_name=%s
                             AND udt_name NOT IN ('geometry','geography','raster')
                           ORDER BY ordinal_position""", (schema, table_name))
            cols = [c[0] for c in cur.fetchall()]
            if not cols:
                print(f"[data] {diagnose(conn, fqn, schema, table_name)}", file=sys.stderr)
                raise HTTPException(404, f"{table_name} is not readable by this service yet.")
            quoted = ", ".join(f'"{c}"' for c in cols)
            cur.execute(f'SELECT {quoted} FROM "{schema}"."{table_name}" '
                        f'LIMIT %s OFFSET %s', (limit, offset))
            rows = [[None if v is None else v for v in r] for r in cur.fetchall()]
            cur.execute(f'SELECT count(*) FROM "{schema}"."{table_name}"')
            total = cur.fetchone()[0]
    finally:
        conn.close()
    return cols, rows, total


def column_map(catalogue_names, source_names):
    """{source column -> catalogue column}. The names in the catalogue do not always match the
    data exactly: another case (School_Nam / school_nam), other separators (school name /
    school_name), or a shapefile's 10-letter cut (school_nam for school_name). Each source
    column is matched once, exact names first."""
    norm = lambda n: re.sub(r"[^a-z0-9]", "", str(n).lower())        # noqa: E731
    out, used = {}, set()
    rules = (lambda c, s: c == s,
             lambda c, s: c.lower() == s.lower(),
             lambda c, s: norm(c) == norm(s),
             # a shapefile cuts field names to 10 letters: the catalogue may hold the cut name
             lambda c, s: len(c) == 10 and norm(s).startswith(norm(c)) and len(norm(s)) > len(norm(c)),
             lambda c, s: len(s) == 10 and norm(c).startswith(norm(s)) and len(norm(c)) > len(norm(s)))
    for rule in rules:
        for c in catalogue_names:
            if c in out.values():
                continue
            hits = [s for s in source_names if s not in used and rule(c, s)]
            if len(hits) == 1:                                 # only a single, sure match
                out[hits[0]] = c
                used.add(hits[0])
    return out


def read_agol(table, limit, offset):
    """Rows of the table's own ArcGIS layer (attributes only), read with the server's account
    for that organisation. The browser never sees the token."""
    src, token, url = _open_layer(table)
    h = arcgis_sources.headers(src)
    q = requests.get(f"{url}/query", timeout=60, headers=h, params={
        "where": "1=1", "outFields": "*", "returnGeometry": "false",
        "resultOffset": offset, "resultRecordCount": limit,
        "f": "json", "token": token}).json()
    if q.get("error"):
        raise HTTPException(502, f"{src.label}: {q['error'].get('message')}")
    feats = q.get("features", [])
    cols = [f["name"] for f in (q.get("fields") or [])]
    rows = [[f["attributes"].get(c) for c in cols] for f in feats]
    count = requests.get(f"{url}/query", timeout=30, headers=h, params={
        "where": "1=1", "returnCountOnly": "true", "f": "json", "token": token}).json()
    return cols, rows, count.get("count", len(rows))
