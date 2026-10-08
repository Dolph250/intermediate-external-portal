#!/usr/bin/env python3
"""
public_api.py - backend of the RSA public Geospatial Data Portal.

Visitors (not RSA staff) browse the catalogued datasets, create an account with
their phone number, request access, and see their tokens once an RSA admin or
data steward approves the request in the internal GeoHub portal.

    GET  /health
    GET  /stats                          portal-wide figures for the home page
    GET  /themes
    GET  /datasets                       public datasets (search/sort happen in the browser)
    GET  /datasets/{fqn}                 one dataset: columns, tags, stats
    GET  /datasets/{fqn}/sample          up to 10 sample rows (not for restricted datasets)
    POST /datasets/{fqn}/view            {visitor}   counts one view per visitor per day
    POST /datasets/{fqn}/share           {platform}  counts a share
    POST /auth/signup                    {firstName,lastName,email,phone,organisation,password}
    POST /auth/login                     {email,password}
    GET  /auth/me
    POST /auth/change-password           {currentPassword,newPassword}
    POST /access/request                 {fqn,usageType,purposes,note}   (signed in)
    GET  /me/access                      my requests and tokens         (signed in)
    POST /data-requests                  {firstName,lastName,email,phone,institution,institutionEmail,
                                          dataRequested,reason,portalUrl,datasets?}  (signed in)
                                          -> one entry in the Data access queue (kind "package"); the admin
                                             picks the dataset(s) when approving; the requester gets a 30-day link

Settings (environment, or ~/.geohub.env on the server):
    PUBLIC_DB_URL         postgresql DSN, e.g. "dbname=rsa_public_portal user=postgres password=... host=localhost"
    OM_URL, OM_TOKEN      Collate (read-only use here)
    PUBLIC_SCHEMAS        comma list of schemas to publish (default: rsa_gisdb.gisdb.public; * = all)
    ACCESS_DB / ACCESS_DB_URL  keep data requests in PostgreSQL (see access_api.py); set the
                          same value for this API and access_api.py so both portals share them
    PUBLIC_EXCLUDE_TAGS   datasets with any of these tags are hidden (default: PII.Sensitive)
    PUBLIC_AUTH_SECRET    signing key for sign-in tokens (generated and saved if missing)
    PUBLIC_PORTAL_ORIGINS allowed browser origins (default *)
    ACCESS_STORE, ACCESS_PUBLIC_URL  shared with access_api.py (same request queue)

Run locally:   python public_api.py init-db      (once)
               uvicorn public_api:app --port 8040 --reload
"""
import base64
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import sys
import threading
import time
from pathlib import Path
from urllib.parse import quote, unquote

import requests
from fastapi import Body, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware

import pgdb   # psycopg2, or pg8000 where Windows blocks psycopg2's DLL

# The access queue and the emails are shared with the internal portal.
import access_api as access
try:
    import mailer
except ImportError:
    mailer = None

OM = os.environ.get("OM_URL", "http://localhost:8585/api/v1").rstrip("/")
OM_TOKEN = os.environ.get("OM_TOKEN", "")
# Schemas to publish (service.database.schema, comma separated). Empty or "*" = every
# table of every service in OpenMetadata.
PUBLIC_SCHEMAS = [s.strip() for s in os.environ.get(
    "PUBLIC_SCHEMAS", "rsa_gisdb.gisdb.public").split(",") if s.strip() and s.strip() != "*"]
EXCLUDE_TAGS = {t.strip() for t in os.environ.get("PUBLIC_EXCLUDE_TAGS", "PII.Sensitive").split(",") if t.strip()}
DB_URL = os.environ.get("PUBLIC_DB_URL", "dbname=rsa_public_portal user=postgres host=localhost")
DATA = Path(os.path.expanduser(os.environ.get("GEOHUB_DATA", "~/geohub_data")))
DATA.mkdir(parents=True, exist_ok=True)
CACHE_SECONDS = int(os.environ.get("PUBLIC_CACHE_SECONDS", "300"))
TOKEN_DAYS = 7

app = FastAPI(title="RSA Geospatial Data Portal API", version="1.0.0",
              description="Public catalogue, visitor accounts and data-access requests.")
app.add_middleware(CORSMiddleware,
                   allow_origins=[o.strip() for o in os.environ.get("PUBLIC_PORTAL_ORIGINS", "*").split(",") if o.strip()],
                   allow_methods=["GET", "POST", "OPTIONS"], allow_headers=["*"])


# ================================================================== database
def db():
    try:
        return pgdb.connect(DB_URL, timeout=10)
    except ImportError:
        raise HTTPException(500, "No PostgreSQL driver could be loaded. Run: pip install pg8000")
    except Exception as e:
        print(f"[db] cannot connect to PUBLIC_DB_URL: {type(e).__name__}: {e}", file=sys.stderr)
        raise HTTPException(503, f"The portal database is not reachable ({type(e).__name__}).")


def query(sql, params=(), one=False):
    conn = db()
    try:
        cur = conn.cursor()
        cur.execute(sql, params)
        if cur.description is None:
            cur.close()
            return None
        out = pgdb.rows(cur)
        cur.close()
        return (out[0] if out else None) if one else out
    finally:
        conn.close()


def init_db():
    sql = (Path(__file__).with_name("schema.sql")).read_text(encoding="utf-8")
    conn = db()
    try:
        pgdb.run_script(conn, sql)
    finally:
        conn.close()


# ================================================================== passwords + tokens
def hash_password(pw):
    """scrypt (memory-hard) with a random salt; the password itself is never stored."""
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(pw.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=64)
    return "scrypt$16384$8$1$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(dk).decode()


def check_password(pw, stored):
    try:
        algo, n, r, p, salt, dk = stored.split("$")
        got = hashlib.scrypt(pw.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p),
                             dklen=len(base64.b64decode(dk)))
        return hmac.compare_digest(got, base64.b64decode(dk))
    except Exception:
        return False


def password_ok(pw):
    return 8 <= len(pw) <= 64 and all(re.search(x, pw) for x in (r"[A-Z]", r"[a-z]", r"\d", r"[^A-Za-z0-9]"))


def _secret():
    s = os.environ.get("PUBLIC_AUTH_SECRET")
    if s:
        return s.encode()
    f = DATA / ".public_auth_secret"
    if not f.exists():
        f.write_text(secrets.token_urlsafe(48))
        try:
            os.chmod(f, 0o600)
        except OSError:
            pass
    return f.read_text().strip().encode()


SECRET = _secret()
_b64 = lambda b: base64.urlsafe_b64encode(b).decode().rstrip("=")
_unb64 = lambda s: base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def make_token(user):
    body = json.dumps({"uid": user["id"], "v": user["session_version"],
                       "exp": int(time.time()) + TOKEN_DAYS * 86400}).encode()
    return _b64(body) + "." + _b64(hmac.new(SECRET, body, hashlib.sha256).digest())


def current_user(authorization):
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Sign in first.")
    try:
        b, sig = authorization.split(" ", 1)[1].strip().split(".", 1)
        body = _unb64(b)
        if not hmac.compare_digest(_unb64(sig), hmac.new(SECRET, body, hashlib.sha256).digest()):
            raise ValueError
        data = json.loads(body)
        if data["exp"] < time.time():
            raise ValueError
    except Exception:
        raise HTTPException(401, "Your session has expired. Please sign in again.")
    u = query("SELECT * FROM public_users WHERE id = %s", (data["uid"],), one=True)
    if not u or u["status"] != "active" or u["session_version"] != data.get("v"):
        raise HTTPException(401, "Your session has expired. Please sign in again.")
    return u


def public_user(u):
    return {"id": u["id"], "firstName": u["first_name"], "lastName": u["last_name"],
            "name": f'{u["first_name"]} {u["last_name"]}', "email": u["email"], "phone": u["phone"],
            "organisation": u["organisation"],
            "createdAt": u["created_at"].isoformat() if u.get("created_at") else None}


# ================================================================== catalogue (from Collate)
_cache = {"at": 0, "rows": []}
_cache_lock = threading.Lock()


def _plain(text):
    s = html.unescape(html.unescape(text or ""))
    s = re.sub(r"<br\s*/?>", " ", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    s = re.sub(r"\*\*(.+?)\*\*", r"\1", s)
    return re.sub(r"\s+", " ", s).strip()


def _om(path, params=None):
    r = requests.get(f"{OM}/{path.lstrip('/')}", params=params, timeout=40,
                     headers={"Authorization": f"Bearer {OM_TOKEN}"})
    if r.status_code == 404:
        raise HTTPException(404, "Not found in the catalogue.")
    r.raise_for_status()
    return r.json()


def _theme(tags):
    for t in tags:
        if t.startswith("Theme."):
            return t.split(".", 1)[1]
    return "Other"


def _shape(t):
    tags = [g["tagFQN"] for g in t.get("tags") or []]
    service = (t.get("service") or {})
    return {
        "fqn": t["fullyQualifiedName"], "name": t["name"],
        "title": t.get("displayName") or t["name"],
        "description": _plain(t.get("description")),
        "theme": _theme(tags),
        # Whole-dataset data type from the "DataType" classification in Collate,
        # e.g. DataType.Point / Line / Polygon / Raster / Table. None if not tagged.
        "dataType": next((x.split(".", 1)[1] for x in tags if x.startswith("DataType.")), None),
        "tags": [x for x in tags if not x.startswith(("Tier.", "Theme.", "DataType."))],
        "tier": next((x.split(".", 1)[1] for x in tags if x.startswith("Tier.")), None),
        "owners": [o.get("displayName") or o.get("name") for o in t.get("owners") or []],
        "source": service.get("displayName") or service.get("name"),
        "columns": len(t.get("columns") or []),
        "updatedAt": t.get("updatedAt"),
        "restricted": any(x.startswith("Tier.Tier1") or x.endswith(".Sensitive") for x in tags),
        "_tags": tags,
    }


def catalogue():
    with _cache_lock:
        if time.time() - _cache["at"] < CACHE_SECONDS and _cache["rows"]:
            return _cache["rows"]
    rows = []
    for schema in (PUBLIC_SCHEMAS or [None]):
        after = None
        while True:
            params = {"limit": 200, "fields": "owners,tags,columns"}
            if schema:
                params["databaseSchema"] = schema
            if after:
                params["after"] = after
            page = _om("tables", params)
            for t in page.get("data", []):
                row = _shape(t)
                if not EXCLUDE_TAGS & set(row["_tags"]):
                    rows.append(row)
            after = page.get("paging", {}).get("after")
            if not after:
                break
    with _cache_lock:
        _cache.update(at=time.time(), rows=rows)
    return rows


def find(fqn):
    fqn = unquote(unquote(fqn))
    for r in catalogue():
        if r["fqn"] == fqn:
            return r
    raise HTTPException(404, "That dataset is not published on this portal.")


# ================================================================== usage figures
def _access_stats():
    """Downloads and API calls, counted by access_api for every token use."""
    f = Path(os.path.expanduser(os.environ.get("ACCESS_STATS", str(access.STORE.with_name("access_stats.json")))))
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}


def _counts(table, fqn=None):
    try:
        if fqn:
            return query(f"SELECT count(*) AS n FROM {table} WHERE fqn = %s", (fqn,), one=True)["n"]
        return {r["fqn"]: r["n"] for r in query(f"SELECT fqn, count(*) AS n FROM {table} GROUP BY fqn")}
    except HTTPException:
        return 0 if fqn else {}


def _with_stats(rows):
    views, shares, acc = _counts("dataset_views"), _counts("dataset_shares"), _access_stats()
    out = []
    for r in rows:
        a = acc.get(r["fqn"], {})
        out.append({**{k: v for k, v in r.items() if k != "_tags"},
                    "views": views.get(r["fqn"], 0), "shares": shares.get(r["fqn"], 0),
                    "downloads": a.get("calls", 0)})
    return out


# ================================================================== public routes
@app.get("/health")
def health():
    try:
        query("SELECT 1 AS ok", one=True)
        database = "connected"
    except HTTPException as e:
        database = e.detail
    return {"ok": True, "database": database, "schemas": PUBLIC_SCHEMAS}


@app.get("/stats")
def stats():
    rows = _with_stats(catalogue())
    try:
        users = query("SELECT count(*) AS n FROM public_users", one=True)["n"]
    except HTTPException:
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
def dataset(fqn: str):
    row = find(fqn)
    t = _om(f"tables/name/{requests.utils.quote(row['fqn'], safe='')}",
            {"fields": "columns,tags,owners,extension"})
    detail = _with_stats([row])[0]
    detail["columnList"] = [{"name": c["name"], "type": c.get("dataTypeDisplay") or c.get("dataType"),
                             "description": _plain(c.get("description"))} for c in t.get("columns") or []]
    detail["descriptionHtml"] = t.get("description") or ""
    detail["provider"] = (t.get("extension") or {}).get("provider")
    detail["arcgis"] = bool((t.get("extension") or {}).get("agolItemId"))
    return detail


@app.get("/datasets/{fqn}/sample")
def sample(fqn: str):
    row = find(fqn)
    if row["restricted"]:
        raise HTTPException(403, "Sample rows are not shown for restricted datasets.")
    t = _om(f"tables/name/{requests.utils.quote(row['fqn'], safe='')}", {"fields": "sampleData"})
    sd = t.get("sampleData") or {}
    return {"columns": sd.get("columns") or [], "rows": (sd.get("rows") or [])[:10]}


@app.post("/datasets/{fqn}/view")
def view(fqn: str, payload: dict = Body(default={}), x_forwarded_for: str = Header(default="")):
    row = find(fqn)
    visitor = hashlib.sha256((str(payload.get("visitor") or "") + "|" + (x_forwarded_for or "")).encode()
                             ).hexdigest()[:24]
    try:
        query("INSERT INTO dataset_views (fqn, visitor) VALUES (%s, %s) ON CONFLICT DO NOTHING",
              (row["fqn"], visitor))
    except HTTPException:
        pass                                   # counting must never break the page
    return {"views": _counts("dataset_views", row["fqn"])}


@app.post("/datasets/{fqn}/share")
def share(fqn: str, payload: dict = Body(default={})):
    row = find(fqn)
    platform = str(payload.get("platform") or "link")[:20]
    try:
        query("INSERT INTO dataset_shares (fqn, platform) VALUES (%s, %s)", (row["fqn"], platform))
    except HTTPException:
        pass
    return {"shares": _counts("dataset_shares", row["fqn"])}


# ================================================================== accounts
_fails = {}


@app.post("/auth/signup")
def signup(payload: dict = Body(...)):
    first = (payload.get("firstName") or "").strip()
    last = (payload.get("lastName") or "").strip()
    email = (payload.get("email") or "").strip().lower()
    phone = re.sub(r"[\s-]", "", payload.get("phone") or "")
    org = (payload.get("organisation") or "").strip() or None
    pw = payload.get("password") or ""
    if not first or not last:
        raise HTTPException(400, "Enter your first and last name.")
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        raise HTTPException(400, "Enter a valid email address.")
    if not re.match(r"^\+?\d{9,15}$", phone):
        raise HTTPException(400, "Enter a valid phone number, e.g. +250788123456.")
    if not password_ok(pw):
        raise HTTPException(400, "Use 8-64 characters with an uppercase letter, a lowercase letter, "
                                 "a number and a special character.")
    if query("SELECT 1 AS x FROM public_users WHERE lower(email) = %s", (email,), one=True):
        raise HTTPException(409, "An account with this email already exists. Sign in instead.")
    uid = secrets.token_hex(12)
    query("""INSERT INTO public_users (id, first_name, last_name, email, phone, organisation, password_hash)
             VALUES (%s, %s, %s, %s, %s, %s, %s)""", (uid, first, last, email, phone, org, hash_password(pw)))
    u = query("SELECT * FROM public_users WHERE id = %s", (uid,), one=True)
    if mailer:
        mailer.send(email, "Welcome to the RSA Geospatial Data Portal",
                    f"Hello {first},\n\nYour account is ready. Browse datasets and request access from "
                    "any dataset page; you will be emailed when a request is approved.\n")
    return {"token": make_token(u), "user": public_user(u)}


@app.post("/auth/login")
def login(payload: dict = Body(...)):
    email = (payload.get("email") or "").strip().lower()
    pw = payload.get("password") or ""
    count, until = _fails.get(email, [0, 0])
    if until > time.time():
        raise HTTPException(429, "Too many attempts. Try again in a few minutes.")
    u = query("SELECT * FROM public_users WHERE lower(email) = %s", (email,), one=True)
    if not u or not check_password(pw, u["password_hash"]):
        count += 1
        _fails[email] = [0, time.time() + 900] if count >= 5 else [count, 0]
        raise HTTPException(401, "Incorrect email or password.")
    if u["status"] != "active":
        raise HTTPException(403, "This account is disabled. Contact info@space.gov.rw.")
    _fails.pop(email, None)
    query("UPDATE public_users SET last_login_at = now() WHERE id = %s", (u["id"],))
    return {"token": make_token(u), "user": public_user(u)}


@app.get("/auth/me")
def me(authorization: str = Header(default="")):
    return public_user(current_user(authorization))


@app.post("/auth/change-password")
def change_password(payload: dict = Body(...), authorization: str = Header(default="")):
    u = current_user(authorization)
    if not check_password(payload.get("currentPassword") or "", u["password_hash"]):
        raise HTTPException(400, "Your current password is not correct.")
    new = payload.get("newPassword") or ""
    if not password_ok(new):
        raise HTTPException(400, "Use 8-64 characters with an uppercase letter, a lowercase letter, "
                                 "a number and a special character.")
    query("UPDATE public_users SET password_hash = %s, session_version = session_version + 1 WHERE id = %s",
          (hash_password(new), u["id"]))
    u = query("SELECT * FROM public_users WHERE id = %s", (u["id"],), one=True)
    return {"token": make_token(u)}


# ================================================================== forgot password
RESET_MINUTES = int(os.environ.get("PASSWORD_RESET_MINUTES", "60"))
_reset_asks = {}                                   # email -> [times of recent requests]


def _portal_url():
    """Where reset links point. Taken from the server settings, never from the browser,
    so nobody can make the email link to another site."""
    return (os.environ.get("PUBLIC_PORTAL_URL") or "http://localhost:5180/rsa-data-portal").rstrip("/")


def _pw_fingerprint(u):
    """Changes whenever the password changes, so a reset link works only once."""
    return hashlib.sha256((u["password_hash"] + str(u["session_version"])).encode()).hexdigest()[:16]


def make_reset_token(u):
    body = json.dumps({"k": "reset", "uid": u["id"], "f": _pw_fingerprint(u),
                       "exp": int(time.time()) + RESET_MINUTES * 60}).encode()
    return _b64(body) + "." + _b64(hmac.new(SECRET, body, hashlib.sha256).digest())


def read_reset_token(token):
    """The account behind a reset link, or None (bad, expired or already used)."""
    try:
        b, sig = (token or "").strip().split(".", 1)
        body = _unb64(b)
        if not hmac.compare_digest(_unb64(sig), hmac.new(SECRET, body, hashlib.sha256).digest()):
            return None
        data = json.loads(body)
        if data.get("k") != "reset" or data.get("exp", 0) < time.time():
            return None
    except Exception:
        return None
    u = query("SELECT * FROM public_users WHERE id = %s", (data.get("uid"),), one=True)
    if not u or u["status"] != "active" or not hmac.compare_digest(_pw_fingerprint(u), data.get("f", "")):
        return None
    return u


def _mask(email):
    name, _, domain = email.partition("@")
    return (name[:2] + "*" * max(1, len(name) - 2)) + "@" + domain


@app.post("/auth/forgot-password")
def forgot_password(payload: dict = Body(...)):
    """Always the same answer, so the form can't be used to find out who has an account."""
    email = (payload.get("email") or "").strip().lower()
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        raise HTTPException(400, "Enter a valid email address.")
    answer = {"status": "sent", "minutes": RESET_MINUTES,
              "message": "If an account uses this email, a link to set a new password is on its way."}
    now = time.time()
    recent = [t for t in _reset_asks.get(email, []) if now - t < 900]
    if len(recent) >= 3:                                 # 3 emails per 15 minutes is plenty
        return answer
    _reset_asks[email] = recent + [now]
    u = query("SELECT * FROM public_users WHERE lower(email) = %s", (email,), one=True)
    if not u or u["status"] != "active":
        return answer
    link = f"{_portal_url()}/reset-password?token={make_reset_token(u)}"
    if not mailer:
        print(f"[auth] password reset link for {email}: {link}", file=sys.stderr)
        return answer
    import html as _html
    mailer.send(u["email"], "Rwanda Space Agency: set a new password",
                f"Hello {u['first_name']},\n\nSomeone (hopefully you) asked to reset the password of your "
                "Geospatial Data Portal account.\n\nSet a new password here (the link works for "
                f"{RESET_MINUTES} minutes and only once):\n{link}\n\n"
                "If you did not ask for this, ignore this email: your password stays the same.\n",
                mailer._wrap("Set a new password",
                             f"<p>Hello {_html.escape(u['first_name'])},</p>"
                             "<p>Someone (hopefully you) asked to reset the password of your Geospatial Data "
                             "Portal account.</p>" + mailer._button(link, "Set a new password")
                             + f"<p style=\"color:#55636F;font-size:13px\">The link works for {RESET_MINUTES} "
                             "minutes and only once. If you did not ask for this, ignore this email: your "
                             "password stays the same.</p>"))
    return answer


@app.get("/auth/reset-password")
def check_reset_link(token: str = ""):
    """Lets the page say straight away when a link has expired or was already used."""
    u = read_reset_token(token)
    return {"valid": bool(u), "email": _mask(u["email"]) if u else None}


@app.post("/auth/reset-password")
def reset_password(payload: dict = Body(...)):
    u = read_reset_token(payload.get("token"))
    if not u:
        raise HTTPException(400, "This link has expired or was already used. Ask for a new one.")
    new = payload.get("password") or ""
    if not password_ok(new):
        raise HTTPException(400, "Use 8-64 characters with an uppercase letter, a lowercase letter, "
                                 "a number and a special character.")
    query("UPDATE public_users SET password_hash = %s, session_version = session_version + 1 WHERE id = %s",
          (hash_password(new), u["id"]))                # also signs the account out everywhere
    _fails.pop(u["email"].lower(), None)                 # lift a lock-out from wrong passwords
    if mailer:
        mailer.send(u["email"], "Rwanda Space Agency: your password was changed",
                    f"Hello {u['first_name']},\n\nThe password of your Geospatial Data Portal account was "
                    "just changed. If this was not you, contact info@space.gov.rw right away.\n")
    return {"status": "changed", "email": u["email"]}


# ================================================================== data access (shared queue)
@app.post("/access/request")
def request_access(payload: dict = Body(...), authorization: str = Header(default="")):
    u = current_user(authorization)
    row = find(payload.get("fqn") or "")
    usage = payload.get("usageType") or "NON_COMMERCIAL"
    purposes = payload.get("purposes") or []
    if usage not in access.USAGE:
        raise HTTPException(400, "Choose commercial or non-commercial use.")
    if not purposes or set(purposes) - access.PURPOSES:
        raise HTTPException(400, "Choose at least one purpose.")
    db_ = access.load()
    if any(r["dataset"] == row["fqn"] and r["email"].lower() == u["email"].lower()
           and r["status"] in ("pending", "approved") for r in db_["requests"]):
        raise HTTPException(409, "You already have a request for this dataset. See your profile.")
    entry = {
        "id": secrets.token_hex(6), "dataset": row["fqn"], "datasetTitle": row["title"],
        "name": f'{u["first_name"]} {u["last_name"]}', "email": u["email"], "phone": u["phone"],
        "organisation": u["organisation"] or "—", "usageType": usage, "purposes": purposes,
        "note": (payload.get("note") or "").strip()[:1000], "restricted": row["restricted"],
        "owners": row["owners"], "status": "pending", "requested": time.strftime("%Y-%m-%d %H:%M"),
        "token": None, "expires": None, "source": "public", "publicUserId": u["id"],
    }
    db_["requests"].insert(0, entry)
    access.save(db_)
    emailed = mailer.request_received(entry) if mailer else None
    return {"id": entry["id"], "status": "pending", "restricted": entry["restricted"], "emailed": emailed}


EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_DATASETS_PER_REQUEST = 10


@app.post("/data-requests")
def data_request(payload: dict = Body(...), authorization: str = Header(default="")):
    """One request = one entry in the Data access queue. The visitor describes the data in
    words; the admin chooses which catalogued dataset(s) to send when approving."""
    u = current_user(authorization)
    f = {k: (payload.get(k) or "").strip() for k in
         ("firstName", "lastName", "email", "phone", "institution", "institutionEmail", "dataRequested", "reason")}
    for k, label in (("firstName", "First name"), ("lastName", "Last name"), ("email", "Email"),
                     ("phone", "Phone"), ("institution", "Institution name"),
                     ("institutionEmail", "Institution email"), ("dataRequested", "What data you are asking for"),
                     ("reason", "Description")):
        if not f[k]:
            raise HTTPException(400, f"{label} is required.")
    if not EMAIL_RE.match(f["email"]) or not EMAIL_RE.match(f["institutionEmail"]):
        raise HTTPException(400, "Enter valid email addresses.")
    if not re.fullmatch(r"\+?\d{9,15}", re.sub(r"[\s-]", "", f["phone"])):
        raise HTTPException(400, "Enter a valid phone number, e.g. +250 788 123 456.")
    if len(f["reason"]) < 20:
        raise HTTPException(400, "Describe in a few sentences why you need the data (at least 20 characters).")
    # Optional: the dataset page the visitor came from (the admin can change it when approving).
    fqns = [find(x)["fqn"] for x in (payload.get("datasets") or [])[:MAX_DATASETS_PER_REQUEST]]
    rows = [find(x) for x in fqns]
    portal = (os.environ.get("PUBLIC_PORTAL_URL") or payload.get("portalUrl") or "").rstrip("/")

    ref = secrets.token_hex(4).upper()
    entry = {
        "id": secrets.token_hex(6), "group": ref, "kind": "package", "source": "public",
        "dataRequested": f["dataRequested"][:1000],
        "datasets": fqns, "dataset": fqns[0] if fqns else "",
        "datasetTitle": ", ".join(r["title"] for r in rows) or f["dataRequested"][:120],
        "portalUrl": portal,
        "name": f'{f["firstName"]} {f["lastName"]}', "firstName": f["firstName"], "lastName": f["lastName"],
        "email": u["email"],                        # the signed-in account; the link goes only there
        "contactEmail": f["email"], "phone": f["phone"],
        "organisation": f["institution"][:200], "institutionEmail": f["institutionEmail"],
        "usageType": "DATA_REQUEST", "purposes": [],
        "note": f"What data: {f['dataRequested'][:1000]}\n\nReason: {f['reason'][:2000]}",
        "reason": f["reason"][:2000],
        "restricted": any(r["restricted"] for r in rows), "owners": sorted({o for r in rows for o in r["owners"]}),
        "status": "pending", "requested": time.strftime("%Y-%m-%d %H:%M"), "token": None, "expires": None,
        "publicUserId": u["id"],
    }
    db_ = access.load()
    db_["requests"].insert(0, entry)
    access.save(db_)
    emailed = mailer.package_requested([entry]) if mailer else None
    return {"reference": ref, "status": "pending", "dataRequested": entry["dataRequested"], "emailed": emailed}


@app.get("/me/access")
def my_access(authorization: str = Header(default="")):
    u = current_user(authorization)
    now = time.time()
    rows = []
    for r in access.load()["requests"]:
        if (r.get("email") or "").lower() != u["email"].lower():
            continue
        expired = r.get("status") == "approved" and r.get("expires") and r["expires"] < now
        live = r.get("status") == "approved" and not expired and r.get("token")
        package = r.get("kind") == "package"
        base = os.environ.get("ACCESS_PUBLIC_URL", "").rstrip("/")
        fqns = (r.get("datasets") or ([r["dataset"]] if r.get("dataset") else [])) if package else []
        titles = r.get("datasetTitles") or []
        rows.append({"id": r["id"], "dataset": r["dataset"], "datasetTitle": r.get("datasetTitle"),
                     "dataRequested": r.get("dataRequested"),
                     "decisionReason": r.get("decisionReason") or r.get("declineReason"),
                     "kind": "package" if package else "api", "reference": r.get("group"),
                     "status": "expired" if expired else r["status"], "requested": r.get("requested"),
                     "approved": r.get("approved"), "expires": r.get("expires"),
                     # The same token opens the downloads and the data API (/data/<dataset>).
                     "token": r.get("token") if live else None,
                     "downloadUrl": f'{base}/package/{r["token"]}' if live and package else None,
                     "datasets": [{"fqn": f, "title": titles[i] if i < len(titles) else f.split(".")[-1],
                                   "downloadUrl": f'{base}/package/{r["token"]}/{i + 1}'}
                                  for i, f in enumerate(fqns)] if live else []})
    return {"requests": rows, "publicUrl": os.environ.get("ACCESS_PUBLIC_URL", "").rstrip("/")}


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "init-db":
        init_db()
        print("Tables ready: public_users, dataset_views, dataset_shares")
        if access._store_cfg() is not None:
            access.load()
            print("Data request tables ready:", access.store_label())
    else:
        import uvicorn
        if mailer:
            print(mailer.check())
            print("new-request alerts go to:", ", ".join(mailer.admin_emails()) or "(nobody: set GEOHUB_TEAM)")
        uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PUBLIC_PORT", "8040")))
