"""Where requests, tokens and usage are kept (PostgreSQL table, or the JSON file before it), stats and the use log.
Moved from access_api.py."""
import json
import os
import sys
import time
from fastapi import HTTPException
from pathlib import Path
from access_api import PG, STORE

LATE = ()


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

# The names this section defines; access_api re-exports them (access_api.<name> works).
__all__ = (
    '_dt', 'pgdb', 'STORE_DB_SQL', '_store_ready', '_store_cfg', '_store_conn', '_ts', '_upsert',
    'load', 'save', 'store_label', 'token_covers', 'find_token', 'STATS', 'bump_stats', 'log_use',
)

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
