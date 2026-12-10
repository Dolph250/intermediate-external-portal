"""Usage figures and contacts, and the first public routes (health, datasets, details, map layers).
Moved from public_api.py."""
import access_api as access
import json
import os
import pgdb
import re
import requests
import threading
import time
from fastapi import HTTPException, Header
from pathlib import Path
from portal_db import query
from public_api import INTERNAL_CATALOGUE_URL, PUBLIC_SCHEMAS, app
from public_catalogue import (
    META_GROUPS,
    _blocks,
    _column_detail,
    _glossary,
    _internal,
    _om,
    _om_cached,
    _provider,
    _public_metadata,
)
from public_status import _guard, access_info, catalogue, find, internal_status

# Defined further down public_api.py (or in a later section); public_api fills these in
# (see _wire there), so they are the same objects public_api itself uses.
LATE = ('conn', 'cur')

# The names this section defines; public_api re-exports them (public_api.<name> works).
__all__ = (
    '_contacts', '_owner_email', '_contact', '_db_stats', '_db_access_stats', '_access_stats',
    '_counts', '_layer_file', '_with_stats', 'health', 'stats', 'themes', 'datasets', 'dataset',
    'sample', 'SAMPLE_CACHE_SECONDS', '_sample_cache', '_sample_lock', '_sample', 'PREVIEW_BIG_ROWS',
    'PREVIEW_ROWS_BIG', 'PREVIEW_ROWS_SMALL', 'PREVIEW_GEOM_TYPES', 'PREVIEW_GEOM_NAMES', '_cell',
    'MAP_LIMIT', 'MAP_FIELDS', 'NON_ATTRIBUTE_TYPES', 'map_layer', 'MAP_PAGE_MAX', '_page_cache',
    '_page_lock',
)

# conn: defined only in some runs (a command-line flag); there is no stand-in, so it is
#   missing here exactly when it is missing in public_api.
# Also wired when they exist: conn, cur


# ================================================================== usage figures
_contacts = {}


def _owner_email(kind, name):
    """E-mail of a catalogue user or team (cached an hour); None when it has none."""
    key = (kind, name)
    hit = _contacts.get(key)
    if hit and time.time() - hit[0] < 3600:
        return hit[1]
    email = None
    try:
        e = _om(f"{'teams' if kind == 'team' else 'users'}/name/{requests.utils.quote(name, safe='')}", {})
        email = e.get("email") or None
    except Exception:                                  # noqa: BLE001 - no e-mail rather than no page
        pass
    _contacts[key] = (time.time(), email)
    return email


def _contact(t):
    """{name, email} of the dataset's first owner; RSA's general address when there is none."""
    fallback = {"name": os.environ.get("PUBLIC_CONTACT_NAME", "Rwanda Space Agency"),
                "email": os.environ.get("PUBLIC_CONTACT_EMAIL", "info@space.gov.rw")}
    for o in t.get("owners") or []:
        name = o.get("name")
        if not name:
            continue
        email = _owner_email(o.get("type") or "user", name)
        return {"name": o.get("displayName") or name, "email": email or fallback["email"]}
    return fallback


_db_stats = {"at": 0, "v": {}}


def _db_access_stats():
    """Totals kept by the internal server in the portal database (table data_access_stats); the
    internal server writes there, not to access_stats.json, when it has a database. Read at most
    every 30 seconds."""
    url = os.environ.get("ACCESS_DB_URL", "").strip()
    if not url:
        return {}
    if time.time() - _db_stats["at"] < 30:
        return _db_stats["v"]
    _db_stats["at"] = time.time()
    try:
        conn = pgdb.connect(url, timeout=5)
        try:
            cur = conn.cursor()
            cur.execute("SELECT fqn, calls, downloads FROM data_access_stats")
            _db_stats["v"] = {f: {"calls": int(c or 0), "csv": int(d or 0)} for f, c, d in cur.fetchall()}
            return _db_stats["v"]
        finally:
            conn.close()
    except Exception as e:                             # noqa: BLE001 - no figures rather than no page
        print(f"[stats] portal database: {e}")
        return {}


def _access_stats():
    """Downloads and API calls, counted by access_api for every token use."""
    f = Path(os.path.expanduser(os.environ.get("ACCESS_STATS", str(access.STORE.with_name("access_stats.json")))))
    try:
        stats = json.loads(f.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        stats = {}
    for fqn, s in _db_access_stats().items():          # the database totals are the live ones
        cur = stats.setdefault(fqn, {"calls": 0})
        cur["calls"] = max(cur.get("calls", 0), s["calls"])
        cur["csv"] = max(cur.get("csv", 0), s["csv"])
    # calls made before the totals file existed are only in the log: count those too
    try:
        logged = {}
        for e in access.load().get("log", []):
            m = re.match(r"^/data/(.+?)(/preview|/download\.[a-z]+|/download/[a-z]+)?$", e.get("path") or "")
            if m:
                logged[m.group(1)] = logged.get(m.group(1), 0) + 1
        for fqn, n in logged.items():
            s = stats.setdefault(fqn, {"calls": 0})
            s["calls"] = max(s.get("calls", 0), n)
    except Exception:
        pass
    return stats


def _counts(table, fqn=None):
    try:
        if fqn:
            return query(f"SELECT count(*) AS n FROM {table} WHERE fqn = %s", (fqn,), one=True)["n"]
        return {r["fqn"]: r["n"] for r in query(f"SELECT fqn, count(*) AS n FROM {table} GROUP BY fqn")}
    except HTTPException:
        return 0 if fqn else {}


def _layer_file(fqn):
    """The layer file export_layers.py made for the internal map, if any."""
    d = Path(os.path.expanduser(os.environ.get("MAP_DATA_DIR", "~/geohub_data/layers")))
    f = d / f"{fqn.split('.')[-1]}.geojson.gz"
    return f if f.exists() else None


def _with_stats(rows):
    views, shares, acc = _counts("dataset_views"), _counts("dataset_shares"), _access_stats()
    out = []
    for r in rows:
        a = acc.get(r["fqn"], {})
        out.append({**{k: v for k, v in r.items() if k != "_tags"},
                    "views": views.get(r["fqn"], 0), "shares": shares.get(r["fqn"], 0),
                    "downloads": a.get("calls", 0),
                    # same sources as GET /datasets/{fqn}/map: ArcGIS item, exported layer file, PostGIS
                    "hasMap": (not r["restricted"] or bool(r.get("granted"))) and (r.get("arcgis") or _layer_file(r["fqn"]) is not None
                                                        or r.get("dataType") == "Raster"
                                                        or os.environ.get("PG_ENABLED", "1") != "0")})
    return out


# ================================================================== public routes
@app.get("/health")
def health():
    try:
        query("SELECT 1 AS ok", one=True)
        database = "connected"
    except HTTPException as e:
        database = e.detail
    rows = internal_status()
    internal = ("not set" if not INTERNAL_CATALOGUE_URL else
                f"connected ({len(rows)} datasets)" if rows is not None else f"not reachable: {_internal['error']}")
    return {"ok": True, "database": database, "schemas": PUBLIC_SCHEMAS, "internalCatalogue": internal}


@app.get("/stats")
def stats():
    rows = _with_stats(catalogue())
    try:
        users = query("SELECT count(*) AS n FROM public_users", one=True)["n"]
    except Exception:
        users = None
    return {"datasets": len(rows), "themes": len({r["theme"] for r in rows}),
            "downloads": sum(r["downloads"] for r in rows), "views": sum(r["views"] for r in rows),
            "users": users}


@app.get("/themes")
def themes():
    counts = {}
    for r in catalogue():
        counts[r["theme"]] = counts.get(r["theme"], 0) + 1
    return {"themes": [{"name": k, "count": v} for k, v in sorted(counts.items())]}


@app.get("/datasets")
def datasets():
    return {"datasets": _with_stats(catalogue())}


@app.get("/datasets/{fqn}")
def dataset(fqn: str, authorization: str = Header(default="")):
    row = find(fqn, authorization)
    path = f"tables/name/{requests.utils.quote(row['fqn'], safe='')}"
    try:                                              # with the profile: column statistics on the Metadata tab
        t = _om_cached(path, {"fields": "columns,tags,owners,extension,profile"})
    except Exception:                                 # noqa: BLE001 - older servers: no profile field
        t = _om_cached(path, {"fields": "columns,tags,owners,extension"})
    _guard(row, t)
    detail = _with_stats([row])[0]
    hide = access.hidden_columns(t)                   # columns tagged Sensitive are never shown
    # name / type / description as before, plus public tags, column custom properties and statistics
    detail["columnList"] = [_column_detail(c, row["restricted"])
                            for c in t.get("columns") or [] if c["name"] not in hide]
    detail["columns"] = len(detail["columnList"])
    detail["descriptionHtml"] = t.get("description") or ""
    detail["descriptionBlocks"] = _blocks(t.get("description"))
    detail["provider"] = _provider(t.get("extension"))
    detail["arcgis"] = bool((t.get("extension") or {}).get("agolItemId"))
    # "View More Metadata": the table's public custom properties (PUBLIC_TABLE_FIELDS), by display name
    detail["properties"] = _public_metadata(t.get("extension"))
    detail["metadataGroups"] = META_GROUPS
    detail["glossary"] = _glossary(t)
    detail["access"] = access_info(t)                   # classification, from the internal catalogue
    # who to contact: the dataset's owner in the catalogue (a person or a team), so a new owner
    # shows everywhere at once instead of being written into every description
    detail["contact"] = _contact(t)
    detail["format"] = access.builtin_format(t)     # file type inside the default download ZIP
    try:                                             # vector / table / raster, and the formats offered
        detail["kind"] = access.dataset_package.dataset_kind(t)
        detail["downloadFormats"] = access.dataset_package.format_menu(t)   # all formats, with available/native
        detail["nativeFormat"] = access.dataset_package.native_format(t)
    except Exception:                                # noqa: BLE001 - never break the dataset page
        detail["kind"] = "vector" if detail["format"] == "geojson" else "table"
    if detail["kind"] == "raster":
        detail["hasMap"] = not row["restricted"] or bool(row.get("granted"))
    return detail


@app.get("/datasets/{fqn}/sample")
def sample(fqn: str, authorization: str = Header(default="")):
    """Rows for the Preview tab, read from the dataset itself, with every attribute column.

    A big dataset (more than 30 rows) shows its first 10 rows; a smaller one its first 5
    (or all of them when it has fewer). The rows and the row count come from the data
    (PostGIS, exported layer or ArcGIS, through access_api as the downloads do). If the data
    cannot be read, the catalogue's stored sample (OpenMetadata sampleData) is used instead,
    with the profiler's row count when there is one. Geometry columns are left out of the
    table (they are on the Visualize tab)."""
    row = find(fqn, authorization)
    if row["restricted"] and not row.get("granted"):
        raise HTTPException(403, "Sample rows are not shown for restricted datasets.")
    path = f"tables/name/{requests.utils.quote(row['fqn'], safe='')}"
    try:
        t = _om_cached(path, {"fields": "columns,tags,extension,sampleData,profile"})
    except Exception:                                     # noqa: BLE001 - older servers: no profile field
        t = _om_cached(path, {"fields": "columns,tags,extension,sampleData"})
    _guard(row, t)
    key = (row["fqn"], bool(row.get("granted")))
    with _sample_lock:
        hit = _sample_cache.get(key)
        if hit and time.time() - hit[0] < SAMPLE_CACHE_SECONDS:
            return hit[1]
    out = _sample(row, t)
    with _sample_lock:
        if len(_sample_cache) > 300:
            _sample_cache.clear()
        _sample_cache[key] = (time.time(), out)
    return out


# The preview rows of a dataset change rarely: kept PUBLIC_SAMPLE_CACHE_SECONDS (default 300)
SAMPLE_CACHE_SECONDS = int(os.environ.get("PUBLIC_SAMPLE_CACHE_SECONDS") or "300")
_sample_cache = {}
_sample_lock = threading.Lock()


def _sample(row, t):
    hide = access.hidden_columns(t)                       # Sensitive columns: never in the preview
    attrs = [c["name"] for c in t.get("columns") or []
             if (c.get("dataType") or "").upper() not in PREVIEW_GEOM_TYPES and c["name"].lower() not in PREVIEW_GEOM_NAMES
             and c["name"] not in hide]

    def rows_for(total):
        return PREVIEW_ROWS_BIG if (total or 0) > PREVIEW_BIG_ROWS else PREVIEW_ROWS_SMALL

    def pack(cols, rows, source, total):
        want = rows_for(total)
        keep = [i for i, c in enumerate(cols) if str(c).lower() not in PREVIEW_GEOM_NAMES and c not in hide]
        names = [cols[i] for i in keep]
        order = ([c for c in attrs if c in names] + [c for c in names if c not in attrs]) if attrs else names
        idx = [keep[names.index(c)] for c in order]
        out = [[_cell(r[i]) if i < len(r) else None for i in idx] for r in rows[:want]]
        return {"columns": order or attrs, "rows": out, "rowsShown": len(out), "rowsWanted": want,
                "totalRows": total, "big": (total or 0) > PREVIEW_BIG_ROWS,
                "totalColumns": max(len(attrs), len(order)),
                "hiddenColumns": [c for c in attrs if c not in order] if order else [], "source": source}

    try:                                                  # the data itself, with its row count
        cols, rows, total = access.fetch(row["fqn"], PREVIEW_ROWS_BIG, 0)
        if rows or total == 0:
            return pack(cols, rows, "dataset", total)
    except Exception:                                     # noqa: BLE001 - preview must not break the page
        pass
    sd = t.get("sampleData") or {}
    stored_rows = sd.get("rows") or []
    count = (t.get("profile") or {}).get("rowCount")
    total = int(count) if count is not None else (len(stored_rows) or None)
    if stored_rows:
        return pack(sd.get("columns") or [], stored_rows, "catalogue sample", total)
    return {"columns": attrs, "rows": [], "rowsShown": 0, "rowsWanted": rows_for(total), "totalRows": total,
            "big": False, "totalColumns": len(attrs), "hiddenColumns": [], "source": None}


PREVIEW_BIG_ROWS = int(os.environ.get("PUBLIC_PREVIEW_BIG_ROWS", "30"))     # more rows than this = big
PREVIEW_ROWS_BIG = int(os.environ.get("PUBLIC_PREVIEW_ROWS_BIG", "10"))
PREVIEW_ROWS_SMALL = int(os.environ.get("PUBLIC_PREVIEW_ROWS_SMALL", "5"))
PREVIEW_GEOM_TYPES = {"GEOMETRY", "GEOGRAPHY", "POINT", "MULTIPOINT", "LINESTRING", "MULTILINESTRING",
                      "POLYGON", "MULTIPOLYGON"}
PREVIEW_GEOM_NAMES = {"geom", "geometry", "the_geom", "shape", "wkb_geometry", "geog"}


def _cell(v):
    """JSON-safe preview value: numbers, text and booleans as they are, the rest as text."""
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    if isinstance(v, (bytes, bytearray, memoryview)):
        return f"<{len(bytes(v))} bytes>"
    return str(v)


MAP_LIMIT = int(os.environ.get("PUBLIC_MAP_LIMIT", "5000"))
MAP_FIELDS = int(os.environ.get("PUBLIC_MAP_FIELDS", "6"))
NON_ATTRIBUTE_TYPES = {"GEOMETRY", "GEOGRAPHY", "POINT", "POLYGON", "LINESTRING", "MULTIPOLYGON"}


@app.get("/datasets/{fqn}/map")
def map_layer(fqn: str, limit: int = MAP_LIMIT, authorization: str = Header(default=""), session: str = ""):
    """Features for the "Visualize" sub-tab: geometry in EPSG:4326 (rounded to ~1 m) plus a few
    columns for pop-ups. Enough to see the data; the complete table is the signed-in download."""
    row = find(fqn, authorization, session)
    if row["restricted"] and not row.get("granted"):
        raise HTTPException(403, "The map is not shown for restricted datasets.")
    table = access.om_table(row["fqn"])
    _guard(row, table)
    if access.dataset_package.is_raster(table):   # an image has no features; the map reads /raster
        return {"type": "FeatureCollection", "features": [], "fields": [], "total": 0, "truncated": False,
                "raster": True}
    fields = [c["name"] for c in table.get("columns") or []
              if (c.get("dataType") or "").upper() not in NON_ATTRIBUTE_TYPES
              and c["name"].lower() not in access.GEOM_NAMES
              and c["name"] not in access.hidden_columns(table)][:MAP_FIELDS]
    import arcgis_pages
    feats, total = access.read_geojson(table, max(1, min(limit, MAP_LIMIT)), round_to=5, fields=fields,
                                       simplify=arcgis_pages.MAP_SIMPLIFY)
    return {"type": "FeatureCollection", "features": feats, "fields": fields,
            "total": total, "truncated": total > len(feats)}


# The map in pages, like the internal portal: the first page draws at once, the next ones are added
# while they arrive, until every feature is on the map. The pages come from map_routes.py (PostGIS
# or ArcGIS, cached there); here they keep only the columns the public may see.
MAP_PAGE_MAX = int(os.environ.get("PUBLIC_MAP_PAGE_MAX") or "20000")
_page_cache = {}
_page_lock = threading.Lock()
