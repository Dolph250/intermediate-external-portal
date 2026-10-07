#!/usr/bin/env python3
"""
access_api.py - controlled data sharing for the GeoHub catalogue.

The catalogue tells people what exists. This service is how they get the data
once someone has approved them: a request form, a review step, a token, and a
read-only API they can call from Jupyter.

    request  ->  pending  ->  a GeoHub member approves  ->  token  ->  data

Why a review step: several of these layers are critical infrastructure. A token
that anyone could mint on demand would be sharing by accident. Approval is a
person deciding, and every download is logged against the token.

Endpoints
    POST /access/request              {dataset, name, email, organisation, usageType, purposes}
    GET  /access/requests             the queue, for the team
    POST /access/requests/{id}/approve  {days}
    POST /access/requests/{id}/revoke
    GET  /data/{fqn}?token=&page=&limit=       rows as JSON
    GET  /data/{fqn}/download.csv?token=       the whole table as CSV
    GET  /data/{fqn}/preview?token=            first 10 rows
    GET  /data/{fqn}/download.geojson?token=   the whole layer as GeoJSON, with geometry (EPSG:4326)
    GET  /data/{fqn}/download.zip?token=       data (built-in format) + metadata JSON/CSV + README, zipped
    GET  /package/{token}/{n}                  dataset n of an approved data request: Excel (tables)
                                               or zip with GeoJSON + Shapefile + metadata.json
    GET  /package/{token}                      all datasets of the request in one download
    POST /access/requests/{id}/decline         {reason}  refuse a pending request (emails the requester)

Data requests from the public portal (kind "package") describe the data in words
("dataRequested"); the approver picks the dataset(s): approve {"datasets": [fqn, ...]}.
They are always approved for
PACKAGE_DAYS (default 30) days; the requester gets a private download link by email,
and revoking the request kills the link and sends a second email.

Run (Windows cmd, from D:\\dbinfra\\geohub-portal):
    set OM_TOKEN=<OpenMetadata token>        to read the catalogue
    set PG_PASSWORD=<chatbot_ro password>    to read gisdb
    set AGOL_USER=... & set AGOL_PASSWORD=...  to read ArcGIS layers
    python access_api.py
"""
import csv
import io
import json
import os
import secrets
import time
import uuid
from pathlib import Path

import psycopg2
import requests

import mailer
from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, Response, StreamingResponse

OM = os.environ.get("OM_URL", "http://localhost:8585/api/v1")
OM_TOKEN = os.environ.get("OM_TOKEN", "")
PORT = int(os.environ.get("ACCESS_PORT", "8030"))
STORE = Path(os.environ.get("ACCESS_STORE", "access_requests.json"))
MAX_ROWS = int(os.environ.get("ACCESS_MAX_ROWS", "5000"))
PACKAGE_DAYS = int(os.environ.get("PACKAGE_DAYS", "30"))

PG = {
    "host": os.environ.get("PG_HOST", "127.0.0.1"),
    "port": int(os.environ.get("PG_PORT", "5434")),
    "dbname": os.environ.get("PG_DB", "gisdb"),
    "user": os.environ.get("PG_USER", "chatbot_ro"),
    "password": os.environ.get("PG_PASSWORD") or os.environ.get("PGPASSWORD", ""),
}

AGOL = os.environ.get("AGOL_URL", "https://disa.maps.arcgis.com")
AGOL_USER = os.environ.get("AGOL_USER", "")
AGOL_PASSWORD = os.environ.get("AGOL_PASSWORD", "")

app = FastAPI(title="GeoHub Data Access", version="1.0.0",
              description="Request access to a catalogued dataset, and read it "
                          "with a token once a GeoHub member has approved you.")
app.add_middleware(CORSMiddleware,
                   allow_origins=[o.strip() for o in os.environ.get("CORS_ORIGINS", "*").split(",") if o.strip()],
                   allow_methods=["GET", "POST"], allow_headers=["*"])

USAGE = {"COMMERCIAL", "NON_COMMERCIAL"}
PURPOSES = {"ACADEMIA", "RESEARCH_AND_DEVELOPMENT", "BUSINESS",
            "JOURNALISM", "GOVERNMENT_USE", "OTHER"}


# ------------------------------------------------------------------ storage
def load():
    if not STORE.exists():
        return {"requests": [], "log": []}
    return json.loads(STORE.read_text(encoding="utf-8"))


def save(db):
    STORE.write_text(json.dumps(db, indent=2), encoding="utf-8")


def find_token(token):
    db = load()
    for r in db["requests"]:
        if r.get("token") == token and r["status"] == "approved":
            if r.get("expires") and r["expires"] < time.time():
                raise HTTPException(403, "That token has expired. Request access again.")
            return db, r
    raise HTTPException(403, "Unknown or unapproved token.")


STATS = Path(os.path.expanduser(os.environ.get("ACCESS_STATS", str(STORE.with_name("access_stats.json")))))


def bump_stats(fqn, path, rows):
    """Permanent per-dataset totals (the call log keeps only the latest 2000)."""
    try:
        stats = json.loads(STATS.read_text(encoding="utf-8")) if STATS.exists() else {}
    except ValueError:
        stats = {}
    s = stats.setdefault(fqn, {"calls": 0, "csv": 0, "rows": 0})
    s["calls"] += 1
    s["rows"] += int(rows or 0)
    if path.endswith(("download.csv", "download.geojson", "download.zip")) or path.startswith("/package"):   # file downloads
        s["csv"] += 1
    s["lastAt"] = time.strftime("%Y-%m-%d %H:%M:%S")
    STATS.write_text(json.dumps(stats, indent=1), encoding="utf-8")


def log_use(db, request, path, rows):
    try:
        bump_stats(request["dataset"], path, rows)
    except OSError:
        pass
    db["log"].append({"at": time.strftime("%Y-%m-%d %H:%M:%S"),
                      "request": request["id"], "email": request["email"],
                      "path": path, "rows": rows})
    db["log"] = db["log"][-2000:]
    save(db)


# ------------------------------------------------------------- catalogue
def om_table(fqn):
    r = requests.get(f"{OM}/tables/name/{fqn}", timeout=30,
                     headers={"Authorization": f"Bearer {OM_TOKEN}"},
                     params={"fields": "columns,owners,extension,tags"})
    if r.status_code == 404:
        raise HTTPException(404, f"{fqn} is not in the catalogue.")
    r.raise_for_status()
    return r.json()


def restricted(table):
    """Tier1 layers and anything tagged Sensitive need a named approval, never
    a blanket one. The approver sees this flag on the request."""
    tags = [t.get("tagFQN", "") for t in (table.get("tags") or [])]
    return any(t.startswith("Tier.Tier1") or t.endswith(".Sensitive") for t in tags)


# --------------------------------------------------------------- requests
@app.post("/access/request")
def request_access(body: dict = Body(...)):
    for field in ("dataset", "name", "email", "organisation", "usageType", "purposes"):
        if not body.get(field):
            raise HTTPException(400, f"{field} is required.")
    if body["usageType"] not in USAGE:
        raise HTTPException(400, f"usageType must be one of {sorted(USAGE)}.")
    bad = set(body["purposes"]) - PURPOSES
    if bad:
        raise HTTPException(400, f"Unknown purposes: {sorted(bad)}.")

    table = om_table(body["dataset"])
    db = load()
    entry = {
        "id": uuid.uuid4().hex[:12],
        "dataset": body["dataset"],
        "datasetTitle": table.get("displayName") or table["name"],
        "name": body["name"], "email": body["email"],
        "organisation": body["organisation"],
        "usageType": body["usageType"], "purposes": body["purposes"],
        "note": body.get("note", ""),
        # where the request came from: the internal GeoHub (staff) or the public portal
        "source": body.get("source") if body.get("source") in ("internal", "public") else "internal",
        "phone": (body.get("phone") or "").strip(),
        "restricted": restricted(table),
        "owners": [o.get("displayName") or o.get("name") for o in (table.get("owners") or [])],
        "status": "pending",
        "requested": time.strftime("%Y-%m-%d %H:%M"),
        "token": None, "expires": None,
    }
    db["requests"].insert(0, entry)
    save(db)
    entry_mail = mailer.request_received(entry)
    return {"id": entry["id"], "status": "pending",
            "message": "Request recorded. A GeoHub member will review it; you will "
                       "receive a token by email once it is approved.",
            "restricted": entry["restricted"], "emailed": entry_mail}


@app.get("/access/requests")
def list_requests(status: str = None):
    db = load()
    rows = [dict(r, token=("issued" if r.get("token") else None)) for r in db["requests"]]
    if status:
        rows = [r for r in rows if r["status"] == status]
    return {"requests": rows, "pending": sum(1 for r in db["requests"] if r["status"] == "pending")}


@app.post("/access/requests/{rid}/approve")
def approve(rid: str, body: dict = Body(default={})):
    db = load()
    for r in db["requests"]:
        if r["id"] == rid:
            if r["status"] == "approved":
                return {"token": r["token"], "already": True}
            if r.get("kind") == "package":
                # The visitor described the data in words; the approver says which dataset(s) to send:
                #   POST /access/requests/<id>/approve  {"datasets": ["rsa_gisdb.gisdb.public.power_mv_rw", ...]}
                chosen = body.get("datasets") or r.get("datasets") or ([r["dataset"]] if r.get("dataset") else [])
                if isinstance(chosen, str):
                    chosen = [x.strip() for x in chosen.split(",") if x.strip()]
                if not chosen:
                    raise HTTPException(400, "Choose which catalogued dataset(s) to send for this request "
                                             f"(they asked for: {r.get('dataRequested') or '-'}).")
                tables = [om_table(x) for x in dict.fromkeys(chosen)]
                r["datasets"] = [x["fullyQualifiedName"] for x in tables]
                r["dataset"] = r["datasets"][0]
                r["datasetTitles"] = [x.get("displayName") or x["name"] for x in tables]
                r["datasetTitle"] = ", ".join(r["datasetTitles"])
            r["token"] = secrets.token_urlsafe(24)
            r["status"] = "approved"
            r["approvedBy"] = body.get("approvedBy", "GeoHub")
            r["approved"] = time.strftime("%Y-%m-%d %H:%M")
            days = int(body.get("days", 90))
            if r.get("kind") == "package":
                days = PACKAGE_DAYS                      # data requests always last 30 days
            r["expires"] = time.time() + days * 86400 if days else None
            save(db)
            mailed = mailer.package_approved(r, days) if r.get("kind") == "package" else mailer.approved(r, days)
            return {"token": r["token"], "emailed": mailed, "expires_in_days": days, "email": r["email"],
                    "message": "Send this token to the requester. It is shown once here, "
                               "but stays in access_requests.json."}
    raise HTTPException(404, "No such request.")


@app.post("/access/requests/{rid}/revoke")
def revoke(rid: str):
    db = load()
    for r in db["requests"]:
        if r["id"] == rid:
            r["status"] = "revoked"
            r["token"] = None
            r["revoked"] = time.strftime("%Y-%m-%d %H:%M")
            save(db)
            mailer.package_revoked(r) if r.get("kind") == "package" else mailer.revoked(r)
            return {"revoked": rid}
    raise HTTPException(404, "No such request.")


@app.get("/access/log")
def usage_log(limit: int = 100):
    return {"log": load()["log"][-limit:][::-1]}


# ------------------------------------------------------------------- data
# ------------------------------------------------------------------ exported layers
# When this server can't reach PostGIS (PG_ENABLED=0), rows come from the layer
# files that export_layers.py produced for the map (MAP_DATA_DIR/<table>.geojson.gz).
# Each feature's properties are the table's columns; geometry is left out, as for
# PostGIS rows. Files are re-read automatically when a newer export is uploaded.
import gzip
import threading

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


def read_postgis(table_name, limit, offset):
    if os.environ.get("PG_ENABLED", "1") == "0":
        return read_exported(table_name, limit, offset)
    if not PG["password"]:
        raise HTTPException(500, "PG_PASSWORD is not set on this service.")
    conn = psycopg2.connect(**PG)
    try:
        conn.set_session(readonly=True, autocommit=True)
        with conn.cursor() as cur:
            cur.execute("SET statement_timeout = 30000")
            cur.execute("""SELECT column_name FROM information_schema.columns
                           WHERE table_schema='public' AND table_name=%s
                             AND udt_name NOT IN ('geometry','geography')
                           ORDER BY ordinal_position""", (table_name,))
            cols = [c[0] for c in cur.fetchall()]
            if not cols:
                raise HTTPException(404, f"{table_name} is not readable by this service.")
            quoted = ", ".join(f'"{c}"' for c in cols)
            cur.execute(f'SELECT {quoted} FROM public."{table_name}" '
                        f'LIMIT %s OFFSET %s', (limit, offset))
            rows = [[None if v is None else v for v in r] for r in cur.fetchall()]
            cur.execute(f'SELECT count(*) FROM public."{table_name}"')
            total = cur.fetchone()[0]
    finally:
        conn.close()
    return cols, rows, total


def read_agol(item_id, limit, offset):
    token = os.environ.get("AGOL_TOKEN")
    if not token:
        if not (AGOL_USER and AGOL_PASSWORD):
            raise HTTPException(500, "ArcGIS credentials are not set on this service.")
        token = requests.post(f"{AGOL}/sharing/rest/generateToken", timeout=30, data={
            "username": AGOL_USER, "password": AGOL_PASSWORD, "referer": AGOL,
            "expiration": 60, "f": "json"}).json().get("token")
    meta = requests.get(f"{AGOL}/sharing/rest/content/items/{item_id}", timeout=30,
                        params={"f": "json", "token": token}).json()
    url = meta.get("url")
    if not url:
        raise HTTPException(404, "That ArcGIS item has no service URL.")
    q = requests.get(f"{url}/0/query", timeout=60, params={
        "where": "1=1", "outFields": "*", "returnGeometry": "false",
        "resultOffset": offset, "resultRecordCount": limit,
        "f": "json", "token": token}).json()
    feats = q.get("features", [])
    cols = [f["name"] for f in (q.get("fields") or [])]
    rows = [[f["attributes"].get(c) for c in cols] for f in feats]
    count = requests.get(f"{url}/0/query", timeout=30, params={
        "where": "1=1", "returnCountOnly": "true", "f": "json", "token": token}).json()
    return cols, rows, count.get("count", len(rows))


# ---------------------------------------------------------- geometry (map + GeoJSON)
# The rows above leave geometry out. These helpers return features WITH geometry, in
# EPSG:4326, for the public portal's map ("Visualize") and the GeoJSON download.
GEOM_NAMES = {"geom", "geometry", "the_geom", "shape", "wkb_geometry", "geog"}
_geo_cache = {}


def _round(coords, nd):
    if coords and isinstance(coords[0], (int, float)):
        return [round(c, nd) for c in coords]
    return [_round(c, nd) for c in coords]


def _shape_features(feats, round_to=None, fields=None):
    out = []
    for f in feats:
        g = f.get("geometry")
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


def _postgis_features(table_name, limit):
    conn = psycopg2.connect(**PG)
    try:
        conn.set_session(readonly=True, autocommit=True)
        with conn.cursor() as cur:
            cur.execute("SET statement_timeout = 30000")
            cur.execute("""SELECT column_name, udt_name FROM information_schema.columns
                           WHERE table_schema='public' AND table_name=%s ORDER BY ordinal_position""",
                        (table_name,))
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
                f'FROM public."{table_name}" WHERE "{geo}" IS NOT NULL LIMIT %s', (limit,))
            feats = [{"type": "Feature", "geometry": json.loads(r[0]) if r[0] else None,
                      "properties": dict(zip(attrs, r[1:]))} for r in cur.fetchall()]
            cur.execute(f'SELECT count(*) FROM public."{table_name}" WHERE "{geo}" IS NOT NULL')
            total = cur.fetchone()[0]
    finally:
        conn.close()
    return feats, total


def _agol_features(item_id, limit):
    token = os.environ.get("AGOL_TOKEN")
    if not token:
        if not (AGOL_USER and AGOL_PASSWORD):
            raise HTTPException(500, "ArcGIS credentials are not set on this service.")
        token = requests.post(f"{AGOL}/sharing/rest/generateToken", timeout=30, data={
            "username": AGOL_USER, "password": AGOL_PASSWORD, "referer": AGOL,
            "expiration": 60, "f": "json"}).json().get("token")
    meta = requests.get(f"{AGOL}/sharing/rest/content/items/{item_id}", timeout=30,
                        params={"f": "json", "token": token}).json()
    url = meta.get("url")
    if not url:
        raise HTTPException(404, "That ArcGIS item has no service URL.")
    gj = requests.get(f"{url}/0/query", timeout=60, params={
        "where": "1=1", "outFields": "*", "returnGeometry": "true", "outSR": 4326,
        "resultRecordCount": limit, "f": "geojson", "token": token}).json()
    count = requests.get(f"{url}/0/query", timeout=30, params={
        "where": "1=1", "returnCountOnly": "true", "f": "json", "token": token}).json()
    return gj.get("features", []), count.get("count", len(gj.get("features", [])))


def read_geojson(table, limit, round_to=None, fields=None):
    """Features with geometry for one catalogued table: (features, total).

    Order of sources: ArcGIS item (extension.agolItemId), then the exported layer file
    (MAP_DATA_DIR/<table>.geojson.gz, the same files as the internal map), then PostGIS.
    """
    item = (table.get("extension") or {}).get("agolItemId")
    if item:
        feats, total = _agol_features(item, limit)
    else:
        exported = _exported_features(table["name"])
        if exported is not None:
            feats, total = exported[:limit], len(exported)
        elif os.environ.get("PG_ENABLED", "1") != "0" and PG["password"]:
            feats, total = _postgis_features(table["name"], limit)
        else:
            raise HTTPException(503, f"The map layer of {table['name']} is not available on this server yet. "
                                     "Ask a GeoHub admin to export it (export_layers.py).")
    return _shape_features(feats, round_to, fields), total


def fetch(fqn, limit, offset):
    table = om_table(fqn)
    item = (table.get("extension") or {}).get("agolItemId")
    if item:
        return read_agol(item, limit, offset)
    return read_postgis(table["name"], limit, offset)


@app.get("/data/{fqn}")
def data(fqn: str, token: str = Query(...), page: int = 1, limit: int = 100):
    db, req = find_token(token)
    if req["dataset"] != fqn:
        raise HTTPException(403, f"That token is for {req['dataset']}, not {fqn}.")
    limit = max(1, min(limit, 1000))
    offset = (max(page, 1) - 1) * limit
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
    if req["dataset"] != fqn:
        raise HTTPException(403, f"That token is for {req['dataset']}, not {fqn}.")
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
    if req["dataset"] != fqn:
        raise HTTPException(403, f"That token is for {req['dataset']}, not {fqn}.")
    feats, total = read_geojson(om_table(fqn), MAX_ROWS)
    log_use(db, req, f"/data/{fqn}/download.geojson", len(feats))
    body = json.dumps({"type": "FeatureCollection", "features": feats}, default=str)
    name = fqn.split(".")[-1]
    return Response(body, media_type="application/geo+json",
                    headers={"Content-Disposition": f'attachment; filename="{name}.geojson"'})


# ------------------------------------------------- dataset + metadata as one ZIP
# The "Download" button on the public portal. The ZIP holds (see dataset_package.py):
#     <name>.<geojson|csv>   the data in its own (built-in) format
#     <name>_metadata.json   catalogue metadata, machine-readable
#     <name>_metadata.csv    the same metadata as a table
#     README.txt             a plain-language description of the whole dataset
import dataset_package

builtin_format = dataset_package.builtin_format


@app.get("/data/{fqn}/download.zip")
def download_zip(fqn: str, token: str = Query(...)):
    """The dataset in its built-in format, its metadata (JSON + CSV) and a README, zipped."""
    db, req = find_token(token)
    if req["dataset"] != fqn:
        raise HTTPException(403, f"That token is for {req['dataset']}, not {fqn}.")
    table = om_table(fqn)
    fmt, note = builtin_format(table), None
    if fmt == "geojson":
        try:
            feats, total = read_geojson(table, MAX_ROWS)
            body, file_name, records = dataset_package.build_zip(
                table, "geojson", features=feats, total=total, req=req, max_rows=MAX_ROWS)
        except HTTPException as e:
            if e.status_code not in (404, 503):
                raise
            # the geometry layer is not on this server yet: still give the attribute table
            fmt, note = "csv", f"Geometry was not available on the server ({e.detail}), so the table is CSV."
    if fmt == "csv":
        cols, rows, total = fetch(fqn, MAX_ROWS, 0)
        body, file_name, records = dataset_package.build_zip(
            table, "csv", cols=cols, rows=rows, total=total, req=req, note=note, max_rows=MAX_ROWS)
    log_use(db, req, f"/data/{fqn}/download.zip", records)
    return Response(body, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{file_name}"'})
def _page(title, text, status):
    return HTMLResponse(status_code=status, content=(
        '<div style="font-family:Segoe UI,Arial,sans-serif;max-width:560px;margin:60px auto;color:#1D2A35">'
        f'<div style="border-top:4px solid #009DD7;padding-top:16px"><h2>{title}</h2><p>{text}</p>'
        '<p style="color:#8A949E;font-size:13px">Rwanda Space Agency - Geospatial Data Portal</p></div></div>'))


def _package_request(token):
    """The approved data request behind a download link, or an HTML page explaining why not."""
    db = load()
    r = next((x for x in db["requests"] if x.get("token") and secrets.compare_digest(x["token"], token)), None)
    if not r or r.get("kind") != "package":
        return db, None, _page("Link not valid", "This download link is not valid or has been revoked. "
                               "If you think this is a mistake, reply to the approval email.", 403)
    if r["status"] != "approved":
        return db, None, _page("Access revoked", "Access to this data has been revoked.", 403)
    if r.get("expires") and r["expires"] < time.time():
        return db, None, _page("Link expired", "This download link has expired (access lasts 30 days). "
                               "You can request the data again on the Geospatial Data Portal.", 410)
    return db, r, None


def _build_one(r, fqn):
    import data_package
    table = om_table(fqn)
    portal = (r.get("portalUrl") or "").rstrip("/")
    url = f"{portal}/datasets/{requests.utils.quote(fqn, safe='')}" if portal else (r.get("datasetUrl") or fqn)
    return data_package.build(table, title=table.get("displayName") or table["name"], url=url, request=r)


@app.get("/package/{token}/{n}")
def package_one(token: str, n: int):
    """One dataset of an approved data request (the approval email has one link per dataset):
    an Excel file (Data + Metadata sheets) for tables, or a zip with GeoJSON + Shapefile +
    metadata.json for map layers."""
    import data_package
    db, r, refused = _package_request(token)
    if refused:
        return refused
    fqns = r.get("datasets") or ([r["dataset"]] if r.get("dataset") else [])
    if not 1 <= n <= len(fqns):
        return _page("Not found", "This request has no such dataset.", 404)
    try:
        name, media, blob = _build_one(r, fqns[n - 1])
    except data_package.PackageError as e:
        return _page("Not available yet", f"{e} The RSA team has been told; please try again later.", 503)
    log_use(db, dict(r, dataset=fqns[n - 1]), "/package", 0)
    return Response(blob, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.get("/package/{token}")
def package(token: str):
    """Everything in an approved data request: the single file, or one zip holding each dataset's file."""
    import data_package
    import zipfile
    db, r, refused = _package_request(token)
    if refused:
        return refused
    fqns = r.get("datasets") or ([r["dataset"]] if r.get("dataset") else [])
    if not fqns:
        return _page("Nothing to download", "No dataset is attached to this request yet.", 404)
    try:
        files = [_build_one(r, fqn) for fqn in fqns]
    except data_package.PackageError as e:
        return _page("Not available yet", f"{e} The RSA team has been told; please try again later.", 503)
    for fqn in fqns:
        log_use(db, dict(r, dataset=fqn), "/package", 0)
    if len(files) == 1:
        name, media, blob = files[0]
    else:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
            for fname, _, data in files:
                zf.writestr(fname, data)
        name, media, blob = f"RSA_data_{r.get('group') or r['id']}.zip", "application/zip", buf.getvalue()
    return Response(blob, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.post("/access/requests/{rid}/decline")
def decline(rid: str, body: dict = Body(default={})):
    """Refuse a pending request; the requester gets an email with the reason, if one is given."""
    db = load()
    for r in db["requests"]:
        if r["id"] == rid:
            if r["status"] != "pending":
                raise HTTPException(409, f"This request is {r['status']}; only pending requests can be declined.")
            r["status"] = "declined"
            r["declined"] = time.strftime("%Y-%m-%d %H:%M")
            r["declinedBy"] = body.get("declinedBy", "GeoHub")
            r["declineReason"] = (body.get("reason") or "").strip()[:1000]
            save(db)
            return {"declined": rid, "emailed": mailer.declined(r)}
    raise HTTPException(404, "No such request.")


@app.get("/access/mine")
def my_access(request: Request):
    """The signed-in person's own requests, with their token once approved.
    Matched on the email of the portal account that is signed in."""
    try:
        import auth_api                      # same server: reuse its session check
    except ImportError:
        raise HTTPException(503, "Sign-in service not available on this server.")
    who = auth_api.session_from_environ({
        "HTTP_X_GEOHUB_SESSION": request.headers.get("x-geohub-session") or "",
        "HTTP_COOKIE": request.headers.get("cookie") or "",
        "QUERY_STRING": request.url.query or "",
    })
    if not who:
        raise HTTPException(401, "Sign in to see your data access.")
    now = time.time()
    mine = []
    for r in load()["requests"]:
        if (r.get("email") or "").strip().lower() != who["email"].lower():
            continue
        expired = r.get("status") == "approved" and r.get("expires") and r["expires"] < now
        mine.append({
            "id": r["id"], "dataset": r["dataset"], "datasetTitle": r.get("datasetTitle") or r["dataset"],
            "status": "expired" if expired else r.get("status"),
            "requested": r.get("requested"), "approved": r.get("approved"),
            "approvedBy": r.get("approvedBy"), "expires": r.get("expires"),
            "usageType": r.get("usageType"), "purposes": r.get("purposes") or [],
            "restricted": r.get("restricted", False),
            "token": r.get("token") if r.get("status") == "approved" and not expired else None,
        })
    return {"email": who["email"], "requests": mine,
            "publicUrl": os.environ.get("ACCESS_PUBLIC_URL", "").rstrip("/")}


@app.get("/stats")
def dataset_stats():
    """Per-dataset download totals (used by the public portal)."""
    try:
        return json.loads(STATS.read_text(encoding="utf-8")) if STATS.exists() else {}
    except ValueError:
        return {}


@app.get("/health")
def health():
    db = load()
    return {"ok": True, "requests": len(db["requests"]),
            "pending": sum(1 for r in db["requests"] if r["status"] == "pending"),
            "store": str(STORE.resolve())}


@app.post("/access/mail/test")
def mail_test(body: dict = Body(...)):
    """Send one test email, to check the SMTP settings."""
    return mailer.send(body["to"], "GeoHub: test email",
                       "If you can read this, GeoHub can send email.")


@app.post("/access/requests/{rid}/resend")
def resend(rid: str):
    """Email an approved request its token again, or a pending one its receipt."""
    for r in load()["requests"]:
        if r["id"] == rid:
            if r["status"] == "approved" and r.get("token"):
                if r.get("kind") == "package":
                    return {"emailed": mailer.package_approved(r, None)}
                return {"emailed": mailer.approved(r, None)}
            if r["status"] == "pending":
                return {"emailed": mailer.request_received(r)}
            raise HTTPException(409, f"This request is {r['status']}; nothing to send.")
    raise HTTPException(404, "No such request.")


if __name__ == "__main__":
    if not OM_TOKEN:
        raise SystemExit("OM_TOKEN is not set.")
    import uvicorn
    print(f"data access on http://localhost:{PORT}   store: {STORE.resolve()}")
    uvicorn.run(app, host="0.0.0.0", port=PORT, log_level="warning")
