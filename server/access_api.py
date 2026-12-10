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
    GET  /data/{fqn}/download.zip?token=       data (built-in format) + metadata.json + README.md, zipped
    GET  /data/{fqn}/formats?token=            formats offered for this dataset (vector / table / raster)
    GET  /data/{fqn}/download/{fmt}?token=     the same ZIP with the data in the chosen format:
                                               geojson shapefile csv kml gpkg (vector data),
                                               geotiff (raster data), csv xlsx json (plain tables)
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
import rwanda_time  # noqa: F401  (first: every time below is Rwanda time)
import csv
import io
import json
import math
import os
import re
import secrets
import sys
import time
import uuid
from pathlib import Path

import requests

import mailer
from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, Response, StreamingResponse

import om_profile  # noqa: F401  - OM_PROFILE picks Collate / local / public OpenMetadata
OM = os.environ.get("OM_URL", "http://localhost:8585/api/v1")
OM_TOKEN = os.environ.get("OM_TOKEN", "")
PORT = int(os.environ.get("ACCESS_PORT", "8030"))
STORE = Path(os.environ.get("ACCESS_STORE", "access_requests.json"))
MAX_ROWS = int(os.environ.get("ACCESS_MAX_ROWS", "5000"))
PACKAGE_DAYS = int(os.environ.get("PACKAGE_DAYS", "30"))

PG = {
    "host": os.environ.get("PG_HOST", "127.0.0.1"),
    "port": int((os.environ.get("PG_PORT") or "5434").strip()),
    "dbname": os.environ.get("PG_DB", "gisdb"),
    "user": os.environ.get("PG_USER", "chatbot_ro"),
    "password": os.environ.get("PG_PASSWORD") or os.environ.get("PGPASSWORD", ""),
}
_service_cache = {}


def _env_for(service, key):
    """PG_HOST_RSADB etc. for one service, else the general PG_HOST."""
    tag = "".join(ch if ch.isalnum() else "_" for ch in (service or "")).upper()
    return os.environ.get(f"PG_{key}_{tag}") if tag else None


def pg_target(fqn=None):
    """Where a table's rows live, worked out from its catalogue name
    service.database.schema.table:

      database  the second part of the name (each table is read from its own database)
      host/port PG_HOST_<SERVICE> / PG_PORT_<SERVICE> if set, otherwise the OpenMetadata
                service connection, otherwise PG_HOST / PG_PORT
      user      PG_USER_<SERVICE>, otherwise PG_USER, otherwise the OpenMetadata username
      password  PG_PASSWORD_<SERVICE>, otherwise PG_PASSWORD (OpenMetadata never
                returns passwords)
    So one PG_PASSWORD is enough when every service uses the same login."""
    parts = (fqn or "").split(".")
    service = parts[0] if len(parts) >= 4 else None
    target = dict(PG)
    target["serviceType"] = None
    if len(parts) >= 4:
        target["dbname"] = parts[1]
    if service:
        if service not in _service_cache:
            conf = {}
            try:
                r = requests.get(f"{OM}/services/databaseServices/name/{service}", timeout=20,
                                 headers={"Authorization": f"Bearer {OM_TOKEN}"})
                if r.ok:
                    conf = ((r.json().get("connection") or {}).get("config") or {})
            except requests.RequestException:
                pass
            _service_cache[service] = conf
        conf = _service_cache[service]
        target["serviceType"] = conf.get("type")
        host_port = conf.get("hostPort") or ""
        if host_port:
            host, _, port = host_port.rpartition(":") if ":" in host_port else (host_port, "", "")
            # OpenMetadata in Docker reaches the PC as host.docker.internal; from the PC it is localhost
            if host in ("host.docker.internal", "docker.for.win.localhost"):
                host = "127.0.0.1"
            target["host"] = host or target["host"]
            if port.isdigit():
                target["port"] = int(port)
        # The login must match the password, which always comes from these settings,
        # so a PG_USER you set wins over the username stored in OpenMetadata.
        if conf.get("username") and not os.environ.get("PG_USER"):
            target["user"] = conf["username"]
        for key, field, cast in (("HOST", "host", str), ("PORT", "port", int),
                                 ("USER", "user", str), ("PASSWORD", "password", str),
                                 ("DB", "dbname", str)):
            v = _env_for(service, key)
            if v:
                target[field] = cast(v)
    return target


def is_postgres(fqn):
    """False when OpenMetadata says the table's service is not PostgreSQL (e.g. ArcGIS Online)."""
    kind = pg_target(fqn).get("serviceType")
    return not kind or kind.lower() in ("postgres", "postgresql", "postgis")


def where_text(fqn, schema, name):
    """Human description of where a table was looked for (for error messages)."""
    pg = pg_target(fqn)
    kind = pg.get("serviceType")
    if kind and kind.lower() not in ("postgres", "postgresql", "postgis"):
        return (f"{name} comes from a {kind} source, not PostgreSQL. Data from that source can only "
                "be downloaded when the table has its ArcGIS item id (custom property agolItemId) set "
                "in OpenMetadata.")
    return (f"{name} was not found in schema \"{schema}\" of database \"{pg['dbname']}\" on "
            f"{pg['host']}:{pg['port']} (user {pg['user']}). Check that this login can read it, or set "
            f"PG_HOST_/PG_PORT_/PG_USER_/PG_PASSWORD_<SERVICE> for this service.")


_db_found = {}                               # fqn -> database that really holds the table


def _find_database(pg, fqn):
    """The catalogue names a database this PostgreSQL does not have (e.g. "gisdb" when the data
    was loaded into "gisdb_2024"): look in every database of the server for schema.table."""
    if fqn in _db_found:
        return _db_found[fqn]
    parts = (fqn or "").split(".")
    schema, name = (parts[-2], parts[-1]) if len(parts) >= 4 else ("public", parts[-1] if parts else "")
    names = []
    for start in (PG["dbname"], "postgres"):
        try:
            conn = pgdb.connect(dict(pg, dbname=start), readonly=True, timeout=20)
        except Exception:                                   # noqa: BLE001
            continue
        try:
            cur = conn.cursor()
            cur.execute("SELECT datname FROM pg_database WHERE NOT datistemplate AND datallowconn ORDER BY datname")
            names = [r[0] for r in cur.fetchall()]
        finally:
            conn.close()
        break
    want = [PG["dbname"]] + sorted(names, key=lambda n: (not n.startswith(pg["dbname"]), n))
    for db in dict.fromkeys(want):
        try:
            conn = pgdb.connect(dict(pg, dbname=db), readonly=True, timeout=20)
        except Exception:                                   # noqa: BLE001
            continue
        try:
            cur = conn.cursor()
            cur.execute("SELECT to_regclass(%s)::text", (f'"{schema}"."{name}"',))
            if cur.fetchone()[0]:
                print(f"[data] database \"{pg['dbname']}\" (from the catalogue) does not exist here; "
                      f"{schema}.{name} found in \"{db}\"", file=sys.stderr)
                _db_found[fqn] = db
                return db
        finally:
            conn.close()
    _db_found[fqn] = None
    return None


def pg_connect(fqn=None):
    """A read-only connection to the database that holds `fqn`
    (psycopg2, or pg8000 where Windows blocks psycopg2's DLL; see pgdb.py).
    OpenMetadata often stores a Docker-only host name (e.g. "postgres" or "db"); when that
    can't be reached from this PC, PG_HOST / PG_PORT are tried instead."""
    pg = pg_target(fqn)
    if not pg["password"]:
        raise HTTPException(500, "PG_PASSWORD is not set on this service.")
    if fqn and _db_found.get(fqn):
        pg = dict(pg, dbname=_db_found[fqn])
    try:
        return pgdb.connect(pg, readonly=True, timeout=20)
    except ImportError:
        raise HTTPException(500, "No PostgreSQL driver could be loaded. Run: pip install pg8000")
    except Exception as first:
        if fqn and "does not exist" in str(first) and "database" in str(first):
            db = _find_database(pg, fqn)
            if db:
                return pgdb.connect(dict(pg, dbname=db), readonly=True, timeout=20)
            raise HTTPException(404, f"The database \"{pg['dbname']}\" named in the catalogue for {fqn} does not "
                                     "exist on this PostgreSQL, and no other database has this table. Set "
                                     "PG_DB_<SERVICE> in run_all.bat to the database that holds it.")
        tried, last = {(pg["host"], int(pg["port"]))}, first
        for host, port in ((PG["host"], PG["port"]), (PG["host"], pg["port"]), ("localhost", pg["port"])):
            if (host, int(port)) in tried:
                continue
            tried.add((host, int(port)))
            try:
                conn = pgdb.connect(dict(pg, host=host, port=int(port)), readonly=True, timeout=20)
            except Exception as e:
                last = e
                continue
            print(f"[data] {pg['host']}:{pg['port']} (from OpenMetadata) not reachable; used "
                  f"{host}:{port} instead", file=sys.stderr)
            return conn
        raise last


def diagnose(conn, fqn, schema, name):
    """Why a table can't be read: missing, or this login has no SELECT permission."""
    pg = pg_target(fqn)
    try:
        cur = conn.cursor()
        cur.execute("SELECT to_regclass(%s)::text", (f'"{schema}"."{name}"',))
        exists = cur.fetchone()[0]
        if not exists:
            cur.execute("""SELECT table_schema FROM information_schema.tables WHERE lower(table_name)=lower(%s)""",
                        (name,))
            other = [x[0] for x in cur.fetchall()]
            return (f'{schema}.{name} does not exist in database "{pg["dbname"]}" on {pg["host"]}:{pg["port"]}'
                    + (f"; found it in schema(s): {', '.join(other)}" if other else
                       ". Check that OpenMetadata points this service at the right database"))
        cur.execute("SELECT has_table_privilege(current_user, %s, 'SELECT')", (exists,))
        if not cur.fetchone()[0]:
            return (f'login "{pg["user"]}" has no permission to read {schema}.{name}. As the table owner '
                    f'(e.g. postgres), run in database "{pg["dbname"]}":  '
                    f'GRANT USAGE ON SCHEMA "{schema}" TO {pg["user"]}; '
                    f'GRANT SELECT ON ALL TABLES IN SCHEMA "{schema}" TO {pg["user"]};')
    except Exception as e:
        return f"{type(e).__name__}: {e}"
    return where_text(fqn, schema, name)


def note_issue(rid, fqn, msg):
    """Keep the last download problem on the request so the admin sees it in Data access."""
    try:
        db = load()
        for x in db["requests"]:
            if x["id"] == rid:
                issues = x.get("packageIssues") or {}
                if msg:
                    issues[fqn] = {"error": msg[:600], "at": time.strftime("%Y-%m-%d %H:%M")}
                else:
                    issues.pop(fqn, None)
                x["packageIssues"] = issues
                save(db)
                return
    except Exception as e:
        print("[package] could not save the issue on the request:", e, file=sys.stderr)


# ArcGIS organisations (DISA ArcGIS Online, RSA GeoHub ArcGIS Enterprise): arcgis_sources.py
import arcgis_sources  # noqa: E402
AGOL = arcgis_sources.DEFAULT.base
AGOL_USER, AGOL_PASSWORD = arcgis_sources.DEFAULT.user, arcgis_sources.DEFAULT.password


def _open_layer(table):
    try:
        return arcgis_sources.open_layer(table)
    except arcgis_sources.SignInError as e:
        raise HTTPException(503, str(e))
    except LookupError as e:
        raise HTTPException(404, str(e))

app = FastAPI(title="GeoHub Data Access", version="1.0.0",
              description="Request access to a catalogued dataset, and read it "
                          "with a token once a GeoHub member has approved you.")


# An unexpected error (a bug, a layer that cannot be read) must still answer the portal in words.
# Without this the server drops the connection without CORS headers and the browser can only say
# "Failed to fetch". Registered before CORSMiddleware, so CORS wraps this answer too.
@app.middleware("http")
async def _explain_errors(request, call_next):
    try:
        return await call_next(request)
    except Exception as e:                                  # noqa: BLE001
        import traceback
        traceback.print_exc()
        from fastapi.responses import JSONResponse
        return JSONResponse({"detail": f"The data server could not prepare this ({type(e).__name__}: {e}). "
                                       "The full error is in the 'data access 8030' window."}, status_code=500)


app.add_middleware(CORSMiddleware,
                   allow_origins=[o.strip() for o in os.environ.get("CORS_ORIGINS", "*").split(",") if o.strip()],
                   allow_methods=["GET", "POST"], allow_headers=["*"])

USAGE = {"COMMERCIAL", "NON_COMMERCIAL"}
PURPOSES = {"ACADEMIA", "RESEARCH_AND_DEVELOPMENT", "BUSINESS",
            "JOURNALISM", "GOVERNMENT_USE", "OTHER"}


# ------------------------------------------------------------------ storage
# Requests are kept in PostgreSQL when ACCESS_DB (a database name, using the PG_HOST /
# PG_PORT / PG_USER / PG_PASSWORD login) or ACCESS_DB_URL (a full postgresql:// URL) is
# set; both portals then read and write the same table. Without it they are kept in
# ACCESS_STORE (access_requests.json), as before. The first time the table is used, any
# requests already in that JSON file are copied into it.
#
#   data_access_requests  one row per request: requester, institution, what they asked
#                         for and why, status, datasets sent, decision reason, who
#                         decided and when, expiry; `record` holds the full entry
#   data_access_log       one row per download / API call
import datetime as _dt

import pgdb

STORE_DB_SQL = """
CREATE TABLE IF NOT EXISTS data_access_requests (
    id                TEXT PRIMARY KEY,
    reference         TEXT,
    kind              TEXT,                 -- package (data request) | api (token)
    source            TEXT,                 -- public | internal
    status            TEXT NOT NULL,        -- pending | approved | declined | revoked
    first_name        TEXT,
    last_name         TEXT,
    full_name         TEXT,
    email             TEXT,                 -- account email; download links go here
    contact_email     TEXT,
    phone             TEXT,
    institution       TEXT,
    institution_email TEXT,
    data_requested    TEXT,                 -- "What data are you asking for?"
    request_reason    TEXT,                 -- the requester's description / reason
    datasets          TEXT,                 -- catalogue names sent, comma separated
    dataset_titles    TEXT,
    decision          TEXT,                 -- approved | declined | revoked
    decision_reason   TEXT,                 -- the admin's reason (required)
    decided_by        TEXT,
    decided_at        TIMESTAMPTZ,
    requested_at      TIMESTAMPTZ,
    expires_at        TIMESTAMPTZ,
    revoked_at        TIMESTAMPTZ,
    record            JSONB NOT NULL,       -- the full entry, including the download token
    updated_at        TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS data_access_requests_status ON data_access_requests (status);
CREATE INDEX IF NOT EXISTS data_access_requests_email  ON data_access_requests (lower(email));
CREATE TABLE IF NOT EXISTS data_access_log (
    id         BIGSERIAL PRIMARY KEY,
    at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    request_id TEXT,
    email      TEXT,
    path       TEXT,
    rows       INTEGER
);
"""
_store_ready = False


def _store_cfg():
    url = os.environ.get("ACCESS_DB_URL", "").strip()
    if url:
        return pgdb.parse_dsn(url)
    name = os.environ.get("ACCESS_DB", "").strip()
    if not name:
        return None
    return {"host": PG["host"], "port": PG["port"], "dbname": name,
            "user": PG["user"], "password": PG["password"]}


def _store_conn():
    global _store_ready
    conn = pgdb.connect(_store_cfg())
    if not _store_ready:
        pgdb.run_script(conn, STORE_DB_SQL)
        if STORE.exists():                    # requests saved to the JSON file before: copy the missing ones
            try:
                old = json.loads(STORE.read_text(encoding="utf-8")).get("requests") or []
            except ValueError:
                old = []
            cur = conn.cursor()
            cur.execute("SELECT id FROM data_access_requests")
            have = {row[0] for row in cur.fetchall()}
            cur.close()
            missing = [r for r in old if r.get("id") and r["id"] not in have]
            if missing:
                _upsert(conn, missing)
                print(f"[store] copied {len(missing)} request(s) from {STORE.resolve()} into the database",
                      file=sys.stderr)
        _store_ready = True
    return conn


def _ts(value):
    """'2026-10-07 10:58' or epoch seconds -> datetime (None stays None)."""
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return _dt.datetime.fromtimestamp(value, _dt.timezone.utc)
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            return _dt.datetime.strptime(str(value), fmt).astimezone()
        except ValueError:
            pass
    return None


def _upsert(conn, requests_):
    cur = conn.cursor()
    for r in requests_:
        ds = r.get("datasets") or ([r["dataset"]] if r.get("dataset") else [])
        cur.execute("""
            INSERT INTO data_access_requests (id, reference, kind, source, status, first_name, last_name,
                full_name, email, contact_email, phone, institution, institution_email, data_requested,
                request_reason, datasets, dataset_titles, decision, decision_reason, decided_by, decided_at,
                requested_at, expires_at, revoked_at, record, updated_at)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb, now())
            ON CONFLICT (id) DO UPDATE SET
                reference=EXCLUDED.reference, kind=EXCLUDED.kind, source=EXCLUDED.source,
                status=EXCLUDED.status, first_name=EXCLUDED.first_name, last_name=EXCLUDED.last_name,
                full_name=EXCLUDED.full_name, email=EXCLUDED.email, contact_email=EXCLUDED.contact_email,
                phone=EXCLUDED.phone, institution=EXCLUDED.institution,
                institution_email=EXCLUDED.institution_email, data_requested=EXCLUDED.data_requested,
                request_reason=EXCLUDED.request_reason, datasets=EXCLUDED.datasets,
                dataset_titles=EXCLUDED.dataset_titles, decision=EXCLUDED.decision,
                decision_reason=EXCLUDED.decision_reason, decided_by=EXCLUDED.decided_by,
                decided_at=EXCLUDED.decided_at, requested_at=EXCLUDED.requested_at,
                expires_at=EXCLUDED.expires_at, revoked_at=EXCLUDED.revoked_at,
                record=EXCLUDED.record, updated_at=now()
            WHERE data_access_requests.record IS DISTINCT FROM EXCLUDED.record""", (
            r["id"], r.get("group"), r.get("kind") or "api", r.get("source"), r.get("status") or "pending",
            r.get("firstName"), r.get("lastName"), r.get("name"), r.get("email"), r.get("contactEmail"),
            r.get("phone"), r.get("organisation"), r.get("institutionEmail"), r.get("dataRequested"),
            r.get("reason") or r.get("note"), ",".join(ds), r.get("datasetTitle"),
            r.get("decision"), r.get("decisionReason"), r.get("decidedBy"), _ts(r.get("decidedAt")),
            _ts(r.get("requested")), _ts(r.get("expires")), _ts(r.get("revoked")),
            json.dumps(r, default=str)))
    cur.close()


def load():
    if _store_cfg() is None:
        if not STORE.exists():
            return {"requests": [], "log": []}
        return json.loads(STORE.read_text(encoding="utf-8"))
    conn = _store_conn()
    try:
        cur = conn.cursor()
        cur.execute("SELECT record FROM data_access_requests ORDER BY requested_at DESC NULLS LAST, id")
        reqs = [r[0] if isinstance(r[0], dict) else json.loads(r[0]) for r in cur.fetchall()]
        cur.execute("SELECT at, request_id, email, path, rows FROM data_access_log ORDER BY id DESC LIMIT 2000")
        log = [{"at": a.strftime("%Y-%m-%d %H:%M:%S") if hasattr(a, "strftime") else str(a),
                "request": rid, "email": em, "path": pa, "rows": ro}
               for a, rid, em, pa, ro in reversed(cur.fetchall())]
        cur.close()
        return {"requests": reqs, "log": log}
    finally:
        conn.close()


def save(db):
    if _store_cfg() is None:
        STORE.write_text(json.dumps(db, indent=2), encoding="utf-8")
        return
    conn = _store_conn()
    try:
        _upsert(conn, db.get("requests") or [])
    finally:
        conn.close()


def store_label():
    cfg = _store_cfg()
    if cfg is None:
        return str(STORE.resolve())
    return f"PostgreSQL {cfg.get('host')}:{cfg.get('port')}/{cfg.get('dbname')} (table data_access_requests)"


def token_covers(req, fqn):
    """A data request (Request data) can cover several datasets; an API token covers one."""
    allowed = req.get("datasets") or [req["dataset"]]
    if fqn not in allowed:
        raise HTTPException(403, f"That token is for {', '.join(allowed)}, not {fqn}.")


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
    entry = {"at": time.strftime("%Y-%m-%d %H:%M:%S"),
             "request": request["id"], "email": request["email"], "path": path, "rows": rows}
    if _store_cfg() is None:
        db["log"].append(entry)
        db["log"] = db["log"][-2000:]
        save(db)
        return
    conn = _store_conn()
    try:
        cur = conn.cursor()
        cur.execute("INSERT INTO data_access_log (request_id, email, path, rows) VALUES (%s,%s,%s,%s)",
                    (request["id"], request["email"], path, int(rows or 0)))
        cur.close()
    finally:
        conn.close()


# ------------------------------------------------------------- catalogue
# ------------------------------------------------------------------ sensitive columns
# A column tagged PII.Sensitive (or any <classification>.Sensitive, or a tag listed in
# PUBLIC_EXCLUDE_TAGS) never leaves this service: not in rows, CSV, GeoJSON, zip, data
# packages, map pop-ups or the public portal's preview. GeoHub staff still see it in GeoHub.
SENSITIVE_TAGS = {t.strip() for t in os.environ.get("PUBLIC_EXCLUDE_TAGS", "PII.Sensitive").split(",") if t.strip()}


# Classification labels that keep a dataset - or a column - off the public portal, by the
# tag's own name in any classification: PII.Sensitive, DataClassification.Confidential, ...
HIDDEN_LABELS = {t.strip().lower() for t in os.environ.get(
    "PUBLIC_HIDDEN_LABELS", "Sensitive,Classified,Confidential,Restricted,Internal").split(",") if t.strip()}


def is_sensitive_tag(fqn):
    return bool(fqn) and (fqn in SENSITIVE_TAGS or fqn.rsplit(".", 1)[-1].lower() in HIDDEN_LABELS)


def hidden_label(tags):
    """The first hiding label among tag FQNs or tag-label dicts (e.g. "Confidential"), else None."""
    for t in tags or []:
        fqn = t.get("tagFQN", "") if isinstance(t, dict) else str(t)
        if is_sensitive_tag(fqn):
            return fqn.rsplit(".", 1)[-1]
    return None


# "isReady" custom property: a dataset is published only when it is ready. Not filled in
# counts as ready (the default is Yes); No / False / 0 keeps it off the public portal.
READY_PROPERTY = os.environ.get("READY_PROPERTY", "isReady")
NOT_READY = {"no", "false", "0", "n", "not ready", "notready", "draft"}


def is_ready(ext):
    v = (ext or {}).get(READY_PROPERTY)
    if isinstance(v, list):
        v = v[0] if v else None
    if v is None or v == "":
        return True
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() not in NOT_READY


# A dataset's (or column's) access level can also be a custom property, e.g. "Classification level"
# = Public / Internal / Confidential. Property names matching PUBLIC_LEVEL_PROPERTY_RX count.
LEVEL_PROPERTY_RX = re.compile(os.environ.get(
    "PUBLIC_LEVEL_PROPERTY_RX", r"classif|access.?level|sensitiv|security.?level|confidential"), re.I)


def level_properties(ext):
    """[(property, value)] of the access-level custom properties that are filled in."""
    out = []
    for k, v in (ext or {}).items():
        if k == READY_PROPERTY or not LEVEL_PROPERTY_RX.search(k):
            continue
        if isinstance(v, list):
            v = v[0] if v else None
        if isinstance(v, dict):
            v = v.get("name") or v.get("displayName")
        if v not in (None, "") and str(v).strip():
            out.append((k, str(v).strip()))
    return out


def _leaf(value):
    return str(value or "").rsplit(".", 1)[-1].strip().lower()


def public_signals(entity):
    """Where the dataset / column is marked Public: tag FQNs and "property = value"."""
    approved = {x.strip().lower() for x in os.environ.get("PUBLIC_APPROVED_LABELS", "Public").split(",") if x.strip()}
    out = [g.get("tagFQN") for g in (entity or {}).get("tags") or []
           if (g.get("source") or "Classification") == "Classification" and _leaf(g.get("tagFQN")) in approved]
    out += [f"{k} = {v}" for k, v in level_properties((entity or {}).get("extension")) if _leaf(v) in approved]
    return out


def hiding_signal(entity):
    """The first thing that keeps it private: a hiding tag (Internal, Confidential ...) or an access-level
    property with such a value. A hiding signal always wins over a Public one."""
    label = hidden_label((entity or {}).get("tags"))
    if label:
        tag = next((g.get("tagFQN") for g in entity.get("tags") or [] if _leaf(g.get("tagFQN")) == label.lower()), label)
        return f"tagged {tag}"
    for k, v in level_properties((entity or {}).get("extension")):
        if _leaf(v) in HIDDEN_LABELS:
            return f"{k} = {v}"
    return None


def is_sensitive_table(table):
    """The whole dataset carries a hiding label (Sensitive, Classified, Confidential, Restricted)."""
    return any(is_sensitive_tag(g.get("tagFQN", "")) for g in (table or {}).get("tags") or [])


def publicly_hidden(table):
    """Why a dataset must never appear on the public portal, or None when it may."""
    why = hiding_signal(table)
    if why:
        return why
    if not is_ready((table or {}).get("extension")):
        return "not ready"
    return None


# Which columns may leave RSA (public portal pages, previews, maps, downloads, API tokens).
#   PUBLIC_COLUMN_RULE=strict  (default) only columns classified Public themselves are shared
#   PUBLIC_COLUMN_RULE=inherit a column without its own classification follows the dataset's
#                              (Public dataset -> shared); a column classified anything else is not
#   PUBLIC_COLUMN_RULE=off     the old rule: every column except Sensitive / Confidential / ... ones
# "Classified Public" = a Classification tag whose name is in PUBLIC_APPROVED_LABELS (default Public),
# e.g. Data Classification.Public or RSA_Access.Public. A hiding label always wins.
COLUMN_RULE = os.environ.get("PUBLIC_COLUMN_RULE", "strict").strip().lower()
APPROVED_LABELS = {x.strip().lower() for x in os.environ.get("PUBLIC_APPROVED_LABELS", "Public").split(",") if x.strip()}
LEVEL_CLASSIFICATIONS = {x.strip().lower().replace(" ", "") for x in os.environ.get(
    "PUBLIC_LEVEL_CLASSIFICATIONS", "Data Classification,RSA_Access").split(",") if x.strip()}


def _class_tags(tags):
    return [t for t in tags or [] if (t.get("source") or "Classification") == "Classification"]


def _is_public_tag(t):
    return (t.get("tagFQN") or "").rsplit(".", 1)[-1].lower() in APPROVED_LABELS


def _is_level_tag(t):
    """A tag that sets an access level (Data Classification.X, RSA_Access.X), not a theme or a type."""
    fqn = t.get("tagFQN") or ""
    return "." in fqn and fqn.split(".", 1)[0].lower().replace(" ", "") in LEVEL_CLASSIFICATIONS


def column_is_public(column, table=None):
    if hiding_signal(column):
        return False                                    # Sensitive / Confidential / Internal ... never
    if COLUMN_RULE == "off":
        return True
    if public_signals(column):
        return True                                     # classified Public itself (tag or property)
    own_level = any(_is_level_tag(t) for t in _class_tags(column.get("tags"))) \
        or level_properties(column.get("extension"))
    if COLUMN_RULE == "inherit" and not own_level:
        return bool(public_signals(table)) and not hiding_signal(table)
    return False


def hidden_columns(table):
    """Names of the table's columns that must not leave RSA (see PUBLIC_COLUMN_RULE)."""
    return {c["name"] for c in (table or {}).get("columns") or [] if not column_is_public(c, table)}


def without_hidden(table):
    """The table entity without its Sensitive columns (for metadata files and READMEs)."""
    hide = hidden_columns(table)
    if not hide:
        return table
    return dict(table, columns=[c for c in table.get("columns") or [] if c["name"] not in hide])


def drop_columns(cols, rows, hide):
    if not hide:
        return cols, rows
    keep = [i for i, c in enumerate(cols) if c not in hide]
    return [cols[i] for i in keep], [[r[i] for i in keep] for r in rows]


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
    # the receipt and the admin alert go out in the background (a slow mail server must not keep
    # the person waiting; the window gives up after 30 s)
    threading.Thread(target=mailer.request_received, args=(dict(entry),), daemon=True).start()
    entry_mail = {"sent": None, "queued": True}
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


def data_kinds(fqns):
    """{fqn: "raster" | "other"}: the emails show image (GeoTIFF) links for an image."""
    out = {}
    for f in fqns:
        try:
            out[f] = "raster" if dataset_package.is_raster(om_table(f)) else "other"
        except Exception:                        # OM down: the email just shows the usual links
            out[f] = "other"
    return out


@app.post("/access/requests/{rid}/approve")
def approve(rid: str, body: dict = Body(default={})):
    db = load()
    for r in db["requests"]:
        if r["id"] == rid:
            if r["status"] == "approved":
                return {"token": r["token"], "already": True}
            reason = (body.get("reason") or "").strip()[:2000]
            if r.get("kind") == "package" and len(reason) < 5:
                raise HTTPException(400, "Write the reason for approving this request (it is saved with the request).")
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
            r["decision"], r["decisionReason"] = "approved", reason
            r["decidedBy"], r["decidedAt"] = r["approvedBy"], r["approved"]
            days = int(body.get("days", 90))
            if r.get("kind") == "package":
                days = PACKAGE_DAYS                      # data requests always last 30 days
            r["expires"] = time.time() + days * 86400 if days else None
            r["dataKinds"] = data_kinds(r.get("datasets") or ([r["dataset"]] if r.get("dataset") else []))
            save(db)
            mailed = mailer.package_approved(r, days) if r.get("kind") == "package" else mailer.approved(r, days)
            print(f"[access] approved {rid} ({r['email']}): email {'sent' if (mailed or {}).get('sent') else 'NOT sent'}",
                  file=sys.stderr)
            return {"token": r["token"], "emailed": mailed, "expires_in_days": days, "email": r["email"],
                    "message": "Send this token to the requester. It is shown once here, "
                               "but stays in the request store."}
    raise HTTPException(404, "No such request.")


@app.post("/access/requests/{rid}/revoke")
def revoke(rid: str, body: dict = Body(default={})):
    """Stop an approved request's links/token. {reason, revokedBy}; the reason is saved
    and, for data requests, included in the email."""
    db = load()
    for r in db["requests"]:
        if r["id"] == rid:
            r["status"] = "revoked"
            r["token"] = None
            r["revoked"] = time.strftime("%Y-%m-%d %H:%M")
            r["revokedBy"] = body.get("revokedBy", "GeoHub")
            r["revokeReason"] = (body.get("reason") or "").strip()[:2000]
            r["decision"] = "revoked"
            if r["revokeReason"]:
                r["decisionReason"] = r["revokeReason"]
            r["decidedBy"], r["decidedAt"] = r["revokedBy"], r["revoked"]
            save(db)
            mailed = mailer.package_revoked(r) if r.get("kind") == "package" else mailer.revoked(r)
            print(f"[access] revoked {rid} ({r['email']}): email {'sent' if (mailed or {}).get('sent') else 'NOT sent'}",
                  file=sys.stderr)
            return {"revoked": rid, "emailed": mailed}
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


# ------------------------------------------------- dataset + metadata as one ZIP
# The "Download" button on the public portal. The ZIP holds (see dataset_package.py):
#     <name>.<geojson|csv>   the data in its own (built-in) format
#     <name>_metadata.json   catalogue metadata, machine-readable
#     README.md              a description of the dataset, its columns and how to open it
import dataset_package

builtin_format = dataset_package.builtin_format


@app.get("/data/{fqn}/download.zip")
def download_zip(fqn: str, token: str = Query(...)):
    """The dataset in its built-in format, its metadata (JSON) and a README.md, zipped."""
    db, req = find_token(token)
    token_covers(req, fqn)
    table = om_table(fqn)
    fmt, note = builtin_format(table), None
    if fmt == "geojson":
        try:
            feats, total = read_geojson(table, MAX_ROWS)
            body, file_name, records = dataset_package.build_zip(
                without_hidden(table), "geojson", features=feats, total=total, req=req, max_rows=MAX_ROWS)
        except HTTPException as e:
            if e.status_code not in (404, 503):
                raise
            # the geometry layer is not on this server yet: still give the attribute table
            fmt, note = "csv", f"Geometry was not available on the server ({e.detail}), so the table is CSV."
    if fmt == "csv":
        cols, rows, total = fetch(fqn, MAX_ROWS, 0)
        body, file_name, records = dataset_package.build_zip(
            without_hidden(table), "csv", cols=cols, rows=rows, total=total, req=req, note=note, max_rows=MAX_ROWS)
    log_use(db, req, f"/data/{fqn}/download.zip", records)
    return Response(body, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{file_name}"'})


# ------------------------------------------------- dataset in a format the visitor chooses
# The format drop-down on the portal's Download sub-tab. Same ZIP layout as above, with vector
# data as GeoJSON, Shapefile, CSV, KML/KMZ or GeoPackage, and raster data as GeoTIFF.
@app.get("/data/{fqn}/formats")
def download_formats(fqn: str, token: str = Query(...)):
    """The formats this dataset can be downloaded in (depends on vector / table / raster)."""
    _, req = find_token(token)
    token_covers(req, fqn)
    table = om_table(fqn)
    return {"kind": dataset_package.dataset_kind(table), "native": dataset_package.native_format(table),
            "formats": dataset_package.format_menu(table)}


@app.get("/data/{fqn}/download/{fmt}")
def download_as(fqn: str, fmt: str, token: str = Query(...)):
    """<name>_<fmt>.zip: the data in format fmt + <name>_metadata.json + README.md."""
    db, req = find_token(token)
    token_covers(req, fqn)
    fmt = fmt.lower().removesuffix(".zip")
    table = om_table(fqn)
    menu = {f["id"]: f for f in dataset_package.format_menu(table)}
    if fmt not in menu:
        raise HTTPException(400, f"Download not possible: {fmt} is not a format this portal delivers. "
                                 f"Choose one of: {', '.join(f['label'] for f in menu.values() if f['available'])}.")
    if not menu[fmt]["available"]:
        raise HTTPException(409, f"Download not possible (format conflict): {menu[fmt]['reason']} Available: "
                                 f"{', '.join(f['label'] for f in menu.values() if f['available'])}.")
    kind = dataset_package.dataset_kind(table)
    public = without_hidden(table)
    try:
        if kind == "raster":
            import data_package
            try:
                data = data_package.read_dataset(table)
            except data_package.PackageError as e:
                raise HTTPException(503, f"The image could not be read: {e}")
            if not data.get("raster"):
                raise HTTPException(503, "This dataset is tagged as an image, but no raster was found on the server.")
            body, file_name, records = dataset_package.build_export(public, "geotiff", raster=data["raster"], req=req,
                                                                    note=data["raster"].get("note"))
        elif kind == "vector":
            try:
                feats, total = read_geojson(table, MAX_ROWS)
            except HTTPException as e:
                if e.status_code not in (404, 503) or fmt not in ("csv", "xlsx", "json"):
                    # 503, not 404: a plain 404 tells the portal this route does not exist
                    raise HTTPException(503 if e.status_code == 404 else e.status_code,
                                        f"{e.detail} Try CSV for the attribute table.")
                cols, rows, total = fetch(fqn, MAX_ROWS, 0)       # attributes only
                body, file_name, records = dataset_package.build_export(
                    public, fmt, cols=cols, rows=rows, total=total, req=req, max_rows=MAX_ROWS,
                    note=f"Geometry was not available on the server ({e.detail}), so only the attributes are included.")
            else:
                body, file_name, records = dataset_package.build_export(
                    public, fmt, features=feats, total=total, req=req, max_rows=MAX_ROWS)
        else:
            cols, rows, total = fetch(fqn, MAX_ROWS, 0)
            body, file_name, records = dataset_package.build_export(
                public, fmt, cols=cols, rows=rows, total=total, req=req, max_rows=MAX_ROWS)
    except (ValueError, RuntimeError) as e:
        raise HTTPException(422, str(e))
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
    """(filename, media, bytes, ok). Never raises: if the rows can't be read, the zip still
    holds metadata.json and a README (with the token) saying the data comes later; the
    real reason is printed in this window for the RSA team."""
    import data_package
    portal = (r.get("portalUrl") or "").rstrip("/")
    url = f"{portal}/datasets/{requests.utils.quote(fqn, safe='')}" if portal else (r.get("datasetUrl") or fqn)
    table = None
    try:
        table = om_table(fqn)
        name, media, blob = data_package.build(table, title=table.get("displayName") or table["name"],
                                               url=url, request=r)
        if (r.get("packageIssues") or {}).get(fqn):
            note_issue(r["id"], fqn, None)
        return name, media, blob, True
    except Exception as e:                       # PackageError, database refused / unreachable, OM down
        msg = str(e.detail) if isinstance(e, HTTPException) else str(e)
        if not isinstance(e, data_package.PackageError):
            msg = f"{type(e).__name__}: {msg}"
        print(f"[package] request {r.get('group') or r['id']} ({r.get('email')}) {fqn}: {msg}", file=sys.stderr)
        note_issue(r["id"], fqn, msg)
    title = (table or {}).get("displayName") or (table or {}).get("name") or fqn.split(".")[-1]
    try:
        name, media, blob = data_package.build_unavailable(table, title=title, url=url, request=r, fqn=fqn)
    except Exception as e:
        print(f"[package] metadata-only zip failed for {fqn}: {type(e).__name__}: {e}", file=sys.stderr)
        name, media = f"{data_package.safe_name(title)}_NOT_INCLUDED.txt", "text/plain"
        blob = (f"{title}\r\nThe data could not be prepared right now. Please try again later.\r\n").encode()
    return name, media, blob, False


_mail_status = {"at": 0, "text": ""}


@app.get("/access/email-status")
def email_status():
    """For GeoHub's Data requests page: are emails really going out? (checked at most once a minute)"""
    if time.time() - _mail_status["at"] > 60:
        _mail_status.update(at=time.time(), text=mailer.check() if mailer else "email: mailer.py missing")
    t = _mail_status["text"]
    return {"ok": t.startswith("email: ON"), "status": t,
            "sender": os.environ.get("SMTP_FROM") or os.environ.get("SMTP_USER") or None,
            "admins": mailer.admin_emails() if mailer else []}


@app.get("/package/{token}/{n}")
def package_one(token: str, n: int):
    """One dataset of an approved data request (the approval email has one link per dataset):
    a zip with the data (Excel for tables; GeoJSON + Shapefile for map layers), metadata.json
    and README.md with the API token."""
    db, r, refused = _package_request(token)
    if refused:
        return refused
    fqns = r.get("datasets") or ([r["dataset"]] if r.get("dataset") else [])
    if not 1 <= n <= len(fqns):
        return _page("Not found", "This request has no such dataset.", 404)
    name, media, blob, ok = _build_one(r, fqns[n - 1])
    if ok:
        log_use(db, dict(r, dataset=fqns[n - 1]), "/package", 0)
    return Response(blob, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.get("/package/{token}")
def package(token: str):
    """Everything in an approved data request: one zip holding each dataset's zip. A dataset
    whose rows can't be read is still there (metadata + note), and NOT_INCLUDED.txt lists it."""
    import zipfile
    db, r, refused = _package_request(token)
    if refused:
        return refused
    fqns = r.get("datasets") or ([r["dataset"]] if r.get("dataset") else [])
    if not fqns:
        return _page("Nothing to download", "No dataset is attached to this request yet.", 404)
    files = [(fqn, *_build_one(r, fqn)) for fqn in fqns]
    for fqn, _, _, _, ok in files:
        if ok:
            log_use(db, dict(r, dataset=fqn), "/package", 0)
    if len(files) == 1:
        _, name, media, blob, _ = files[0]
        return Response(blob, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'})
    buf = io.BytesIO()
    missing = []
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
        used = set()
        for fqn, fname, _, data, ok in files:
            base, dot, ext = fname.rpartition(".")
            k, out = 2, fname
            while out in used:                   # two tables with the same name in different schemas
                out, k = f"{base}_{k}.{ext}" if dot else f"{fname}_{k}", k + 1
            used.add(out)
            zf.writestr(out, data)
            if not ok:
                missing.append(f"  - {fqn.split('.')[-1]}  ({out}: metadata and API token only)")
        if missing:
            zf.writestr("NOT_INCLUDED.txt", "\r\n".join([
                "These datasets could not be read from their source when this file was made.",
                "Their metadata and your API token are included; the RSA team has been told.",
                "Download again later from the same link, or from My data access on the portal.", "",
                *missing]))
    name = f"RSA_data_{r.get('group') or r['id']}.zip"
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.post("/access/requests/{rid}/decline")
def decline(rid: str, body: dict = Body(default={})):
    """Refuse a pending request. {reason (required), declinedBy}; the reason is saved with
    the request and sent to the requester."""
    reason = (body.get("reason") or "").strip()[:2000]
    if len(reason) < 5:
        raise HTTPException(400, "Write the reason for declining this request (it is saved and emailed).")
    db = load()
    for r in db["requests"]:
        if r["id"] == rid:
            if r["status"] != "pending":
                raise HTTPException(409, f"This request is {r['status']}; only pending requests can be declined.")
            r["status"] = "declined"
            r["declined"] = time.strftime("%Y-%m-%d %H:%M")
            r["declinedBy"] = body.get("declinedBy", "GeoHub")
            r["declineReason"] = reason
            r["decision"], r["decisionReason"] = "declined", reason
            r["decidedBy"], r["decidedAt"] = r["declinedBy"], r["declined"]
            save(db)
            mailed = mailer.declined(r)
            print(f"[access] declined {rid} ({r['email']}): email {'sent' if (mailed or {}).get('sent') else 'NOT sent'}",
                  file=sys.stderr)
            return {"declined": rid, "emailed": mailed}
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
        if r.get("source") == "public":           # made on the public portal: listed there, not here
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
            "store": store_label()}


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
                if not r.get("dataKinds"):          # requests approved before images had their own links
                    r = dict(r, dataKinds=data_kinds(r.get("datasets") or ([r["dataset"]] if r.get("dataset") else [])))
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
    print(f"data access on http://localhost:{PORT}   requests stored in: {store_label()}")
    print(mailer.check() if mailer else "email: mailer.py missing")
    if mailer:
        print("new-request alerts go to:", ", ".join(mailer.admin_emails()) or "(nobody: set GEOHUB_TEAM)")
    uvicorn.run(app, host="0.0.0.0", port=PORT, log_level="warning")
