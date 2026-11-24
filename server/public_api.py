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
    GET  /datasets/{fqn}/sample          first rows: 10 if >30 rows, else 5 (not for restricted)
    GET  /datasets/{fqn}/map?limit=      features with geometry for the "Visualize" map (not for restricted)
    GET  /datasets/{fqn}/raster          a light GeoTIFF of an image dataset for the map (not for restricted)
    POST /datasets/{fqn}/view            {visitor}   counts one view per visitor per day
    POST /datasets/{fqn}/share           {platform}  counts a share
    POST /auth/signup(/start)            {firstName,lastName,email,phone,organisation,password} -> code emailed
    POST /auth/signup/resend             {email}
    POST /auth/signup/verify             {email, code} -> account created, {token, user}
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
    PUBLIC_REQUIRE_APPROVAL  1 (default): a dataset appears ONLY when it is classified Public in the
                          internal catalogue (a tag named in PUBLIC_APPROVED_LABELS, e.g.
                          Data Classification.Public), isReady is not No and it has no hiding tag.
                          0 = the old rule: everything not hidden is published.
    PUBLIC_SCHEMAS        comma list of schemas to read (default: * = every source in the catalogue).
                          With PUBLIC_REQUIRE_APPROVAL the classification decides, so * is safe.
    PUBLIC_REQUIRE_ARCGIS_PUBLIC  ArcGIS organisations whose layers must also be shared with Everyone
                          in ArcGIS to appear (default geohub; empty = no such rule), unless the
                          dataset is classified Public in the catalogue
    PUBLIC_APPROVED_LABELS  classification tags that count as the steward's approval (default Public)
    ACCESS_DB / ACCESS_DB_URL  keep data requests in PostgreSQL (see access_api.py); set the
                          same value for this API and access_api.py so both portals share them
    PUBLIC_EXCLUDE_TAGS   datasets with any of these tags are hidden (default: PII.Sensitive)
    PUBLIC_AUTH_SECRET    signing key for sign-in tokens (generated and saved if missing)
    PUBLIC_PORTAL_ORIGINS allowed browser origins (default *)
    PUBLIC_MAP_LIMIT      most features drawn on the "Visualize" map (default 5000)
    PUBLIC_MAP_FIELDS     attribute columns shown in map pop-ups (default 6); the full table needs a download
    RASTER_PREVIEW_MAX_PX longest side of the image drawn on the map (default 2048); RASTER_PREVIEW_MAX_MB
                          largest raster file sent as-is when rasterio is not installed (default 80)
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
from fastapi import Body, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware

import pgdb   # psycopg2, or pg8000 where Windows blocks psycopg2's DLL



def source_label(service):
    """The source system as the public sees it: internal database names get the RSA name
    (rsadb -> RSA GeoHub). More pairs: set PUBLIC_SOURCE_NAMES=rsadb=RSA GeoHub;other=Other name"""
    name = (service or {}).get("displayName") or (service or {}).get("name")
    pairs = dict(p.split("=", 1) for p in os.environ.get("PUBLIC_SOURCE_NAMES", "rsadb=RSA GeoHub;RSA_GeoHub_Enterprise=RSA GeoHub Enterprise;geohub_enterprise=RSA GeoHub Enterprise").split(";") if "=" in p)
    pairs = {k.strip().lower(): v.strip() for k, v in pairs.items()}
    return pairs.get(str(name or "").lower(), name)

def _load_env_file():
    """Read ~/.geohub.env (or GEOHUB_ENV) like the live server does, so the command
    line (python public_api.py init-db) sees the same settings. Values may contain
    spaces (PUBLIC_DB_URL) and the file may have Windows line endings."""
    path = Path(os.path.expanduser(os.environ.get("GEOHUB_ENV", "~/.geohub.env")))
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip().replace("\r", "")
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip().removeprefix("export ").strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        os.environ.setdefault(key, value)


_load_env_file()

# The access queue and the emails are shared with the internal portal.
import access_api as access
try:
    import mailer
except ImportError:
    mailer = None

import om_profile  # noqa: F401  - OM_PROFILE picks Collate / local / public OpenMetadata
OM = os.environ.get("OM_URL", "http://localhost:8585/api/v1").rstrip("/")
OM_TOKEN = os.environ.get("OM_TOKEN", "")
# Schemas to read (service.database.schema, comma separated). Empty or "*" = every table of
# every service in OpenMetadata - the default, because only datasets classified Public internally
# are published (PUBLIC_REQUIRE_APPROVAL), so a dataset made Public in any source appears.
PUBLIC_SCHEMAS = [s.strip() for s in os.environ.get(
    "PUBLIC_SCHEMAS", "*").split(",") if s.strip() and s.strip() != "*"]
# Only datasets a steward classified Public in the internal catalogue are published.
REQUIRE_APPROVAL = os.environ.get("PUBLIC_REQUIRE_APPROVAL", "1").strip().lower() not in ("0", "false", "no", "")
# The internal GeoHub catalogue (catalogue_api.py) already works out, for every dataset, what the public
# portal may do with it ("public" in its /explore list: "Published" or "Hidden: <why>"). This portal
# reads that list, server to server, so both always agree - nothing changes in the internal platform.
#   INTERNAL_CATALOGUE_URL  e.g. https://parking.wheelsgaming.com/geohub/catalogue/portal-api
#                           (locally http://localhost:8010/api); empty = use only this portal's own rules
#   GEOHUB_SERVICE_KEY      the same value as on the internal server (it lets this server read the
#                           catalogue without a staff sign-in). Never put it in the web app.
INTERNAL_CATALOGUE_URL = os.environ.get("INTERNAL_CATALOGUE_URL", "").rstrip("/")
GEOHUB_SERVICE_KEY = os.environ.get("GEOHUB_SERVICE_KEY", "")
INTERNAL_CACHE_SECONDS = int(os.environ.get("INTERNAL_CACHE_SECONDS", "30"))
EXCLUDE_TAGS = {t.strip() for t in os.environ.get("PUBLIC_EXCLUDE_TAGS", "PII.Sensitive").split(",") if t.strip()}
DB_URL = os.environ.get("PUBLIC_DB_URL", "dbname=rsa_public_portal user=postgres host=localhost")
DATA = Path(os.path.expanduser(os.environ.get("GEOHUB_DATA", "~/geohub_data")))
DATA.mkdir(parents=True, exist_ok=True)
CACHE_SECONDS = int(os.environ.get("PUBLIC_CACHE_SECONDS", "30"))
TOKEN_DAYS = 7                                   # sign-in session length
# Public requests are approved at once (restricted datasets still wait for a person).
AUTO_APPROVE = os.environ.get("PUBLIC_AUTO_APPROVE", "1") != "0"
ACCESS_DAYS = int(os.environ.get("PUBLIC_ACCESS_DAYS", "90"))
# 0 = every visit counts (default). Set e.g. PUBLIC_VIEW_WINDOW=1800 to count one view per visitor per 30 min.
VIEW_WINDOW = int(os.environ.get("PUBLIC_VIEW_WINDOW", "0"))

app = FastAPI(title="RSA Geospatial Data Portal API", version="1.0.0",
              description="Public catalogue, visitor accounts and data-access requests.")
@app.middleware("http")
async def _json_errors(request, call_next):
    """An unexpected error becomes a JSON 500 that still passes through CORS,
    so the browser shows the real message instead of a misleading CORS error."""
    try:
        return await call_next(request)
    except Exception as e:  # pragma: no cover
        import traceback
        traceback.print_exc()
        from fastapi.responses import JSONResponse
        return JSONResponse({"detail": f"Server error: {type(e).__name__}: {e}"}, status_code=500)


# ================================================================== public names (no identifiers)
# Visitors never see a catalogue identifier (service.database.schema.table): every answer carries the
# dataset's public name instead (water-tanks-of-rwanda-k3j9x2mq7pna, public_ids.py), and every request
# that names a dataset by its public name is turned back into the identifier before it reaches the
# routes below. The routes themselves keep working with identifiers.
import public_ids  # noqa: E402

_names = {"at": 0, "fwd": {}, "rx": None, "svc": None}


def _public_names():
    """identifier -> public name for every published dataset (refreshed with the catalogue)."""
    if time.time() - _names["at"] > 300 or not _names["fwd"]:
        try:
            rows = catalogue()
        except Exception:                               # noqa: BLE001 - keep the last good list
            rows = None
        if rows is not None:
            fwd = {r["fqn"]: public_ids.slug(r["fqn"], r.get("title"), r.get("theme")) for r in rows}
            services = {k.split(".")[0] for k in fwd} | {x.strip() for x in os.environ.get(
                "PUBLIC_ID_SERVICES", "RSA_GeoHub_Enterprise,rsa_gisdb,ArcGISOnline,Geohub").split(",") if x.strip()}
            known = "|".join(sorted(map(re.escape, fwd), key=len, reverse=True))
            # a known identifier, or any other one of our services (e.g. a dataset granted to one visitor)
            other = r"(?:%s)\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+" % "|".join(map(re.escape, sorted(services)))
            _names.update(at=time.time(), fwd=fwd, svc=services,
                          rx=re.compile(r"(?<![\w.\-])(" + (known + "|" if known else "") + other + r")(?![\w\-])"))
    return _names


def hide_identifiers(text):
    n = _public_names()
    if not n["rx"]:
        return text
    return n["rx"].sub(lambda m: n["fwd"].get(m.group(1)) or public_ids.slug(m.group(1), m.group(1).rsplit(".", 1)[-1]), text)


def _to_identifiers(text):
    """Public names in a request (path, query, JSON body) -> identifiers."""
    return re.sub(r"[a-z0-9][a-z0-9\-]*-[a-z2-7]{%d}(?![a-z0-9\-])" % public_ids.CODE_LEN,
                  lambda m: public_ids.resolve(m.group(0)), text)


class PublicNames:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        from urllib.parse import quote as _q, unquote as _u
        path = scope.get("path") or ""
        if public_ids.CODE_RX.search(path.rstrip("/").split("/")[-1]) or re.search(r"-[a-z2-7]{%d}/" % public_ids.CODE_LEN, path):
            _public_names()                              # the codes of the published datasets are known
        new_path = "/".join(_to_identifiers(_u(p)) for p in path.split("/"))
        if new_path != path:
            scope = dict(scope, path=new_path, raw_path="/".join(_q(p, safe="") for p in new_path.split("/")).encode())
        qs = (scope.get("query_string") or b"").decode("latin-1")
        if qs and re.search(r"-[a-z2-7]{%d}" % public_ids.CODE_LEN, qs):
            scope = dict(scope, query_string=_to_identifiers(_u(qs)).replace(" ", "%20").encode("latin-1", "ignore"))

        body_done = {"v": False}

        async def recv():
            msg = await receive()
            if msg["type"] == "http.request" and not body_done["v"]:
                chunks = [msg.get("body", b"")]
                while msg.get("more_body"):
                    msg = await receive()
                    chunks.append(msg.get("body", b""))
                body = b"".join(chunks)
                body_done["v"] = True
                if body[:1] in (b"{", b"["):
                    try:
                        body = _to_identifiers(body.decode("utf-8")).encode("utf-8")
                    except UnicodeDecodeError:
                        pass
                return {"type": "http.request", "body": body, "more_body": False}
            return msg

        start, parts = {}, []

        async def snd(msg):
            if msg["type"] == "http.response.start":
                ctype = dict((k.lower(), v) for k, v in msg.get("headers") or []).get(b"content-type", b"")
                if b"json" in ctype or b"text/html" in ctype:
                    start["msg"] = msg
                    return
                return await send(msg)
            if "msg" not in start:
                return await send(msg)
            parts.append(msg.get("body", b""))
            if msg.get("more_body"):
                return
            body = b"".join(parts)
            try:
                body = hide_identifiers(body.decode("utf-8")).encode("utf-8")
            except UnicodeDecodeError:
                pass
            headers = [(k, v) for k, v in start["msg"].get("headers") or [] if k.lower() != b"content-length"]
            headers.append((b"content-length", str(len(body)).encode()))
            await send({**start["msg"], "headers": headers})
            await send({"type": "http.response.body", "body": body, "more_body": False})

        return await self.app(scope, recv, snd)


app.add_middleware(PublicNames)

app.add_middleware(CORSMiddleware,
                   allow_origins=[o.strip() for o in os.environ.get("PUBLIC_PORTAL_ORIGINS", "*").split(",") if o.strip()],
                   # any local dev port (Vite moves to 5181, 5182... when 5180 is busy); set it empty to turn off
                   allow_origin_regex=os.environ.get("PUBLIC_PORTAL_ORIGIN_REGEX", r"http://(localhost|127\.0\.0\.1)(:\d+)?") or None,
                   allow_methods=["GET", "POST", "OPTIONS"], allow_headers=["*"],
                   # the map images say where they go (map_routes.py)
                   expose_headers=["X-Image-Bounds", "X-Image-Quality"])
try:                                    # gzip JSON answers: pages fill much sooner on slow connections
    from json_gzip import JsonGzip
    app.add_middleware(JsonGzip)
except ImportError:                     # json_gzip.py not uploaded yet: answers stay uncompressed
    pass


# ================================================================== database
def db():
    try:
        return pgdb.connect(DB_URL, timeout=10)
    except ImportError:
        raise HTTPException(500, "No PostgreSQL driver could be loaded. Run: pip install pg8000")
    except Exception as e:
        print(f"[db] cannot connect to PUBLIC_DB_URL: {type(e).__name__}: {e}", file=sys.stderr)
        raise HTTPException(503, f"The portal database is not reachable ({type(e).__name__}).")


_schema_ready = False


def ensure_schema():
    """CREATE TABLE IF NOT EXISTS ... once per process, so a new database just works."""
    global _schema_ready
    if not _schema_ready:
        init_db()
        _schema_ready = True


def query(sql, params=(), one=False):
    ensure_schema()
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
    f = Path(__file__).with_name("schema.sql")
    sql = f.read_text(encoding="utf-8") if f.exists() else SCHEMA_SQL
    conn = db()
    try:
        pgdb.run_script(conn, sql)
    finally:
        conn.close()


SCHEMA_SQL = """-- RSA Public Data Portal - visitor accounts and usage statistics.
-- Safe to run more than once. Works on PostgreSQL 10+ (cPanel) and 18 (your PC).

CREATE TABLE IF NOT EXISTS public_users (
    id               TEXT PRIMARY KEY,                 -- random id, generated by the API
    first_name       TEXT        NOT NULL,
    last_name        TEXT        NOT NULL,
    email            TEXT        NOT NULL,
    phone            TEXT        NOT NULL,
    organisation     TEXT,
    password_hash    TEXT        NOT NULL,             -- scrypt hash: never the password itself
    status           TEXT        NOT NULL DEFAULT 'active',   -- active | disabled
    session_version  INTEGER     NOT NULL DEFAULT 0,   -- bump to sign a user out everywhere
    created_at       TIMESTAMPTZ NOT NULL DEFAULT now(),
    last_login_at    TIMESTAMPTZ
);
CREATE UNIQUE INDEX IF NOT EXISTS public_users_email_key ON public_users (lower(email));

-- One row per visitor per dataset per day = an honest "views" count.
CREATE TABLE IF NOT EXISTS dataset_views (
    fqn      TEXT NOT NULL,
    day      DATE NOT NULL DEFAULT CURRENT_DATE,
    visitor  TEXT NOT NULL,                            -- hashed, not an IP address
    PRIMARY KEY (fqn, day, visitor)
);
CREATE INDEX IF NOT EXISTS dataset_views_fqn ON dataset_views (fqn);

CREATE TABLE IF NOT EXISTS dataset_shares (
    id        BIGSERIAL PRIMARY KEY,
    fqn       TEXT NOT NULL,
    platform  TEXT NOT NULL,                           -- linkedin | x | facebook | whatsapp | email | copy
    at        TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS dataset_shares_fqn ON dataset_shares (fqn);

-- Sign-ups waiting for their email code: the account is created only once the code is entered.
CREATE TABLE IF NOT EXISTS pending_signups (
    email          TEXT PRIMARY KEY,                   -- lower case
    first_name     TEXT        NOT NULL,
    last_name      TEXT        NOT NULL,
    phone          TEXT        NOT NULL,
    organisation   TEXT,
    password_hash  TEXT        NOT NULL,               -- scrypt hash, as in public_users
    code_hash      TEXT        NOT NULL,               -- HMAC of the code: never the code itself
    expires_at     TIMESTAMPTZ NOT NULL,
    attempts       INTEGER     NOT NULL DEFAULT 0,
    sends          INTEGER     NOT NULL DEFAULT 1,
    sent_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""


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


_DESC_BLOCK = re.compile(r"<(p|div|ul|ol|h[1-6]|blockquote)\b[^>]*>(.*?)</\1\s*>", re.S | re.I)


def _desc_line(fragment):
    """One line -> {label, text}. Understands <strong>Label:</strong> text and **Label:** text."""
    fragment = html.unescape(fragment.strip())
    m = (re.match(r"^<(strong|b)>(.*?)</\1>\s*(.*)$", fragment, flags=re.S | re.I)
         or re.match(r"^\*\*()(.+?)\*\*\s*(.*)$", fragment, flags=re.S))
    if m:
        label = re.sub(r"<[^>]+>", "", m.group(2)).strip()
        rest = m.group(3)
    else:
        label, rest = None, fragment
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", rest)).strip()
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    if label is not None:
        text = text.lstrip(":").strip()
        label = label.rstrip(":").strip()
    return {"label": label or None, "text": text} if (label or text) else None


def _desc_loose(text, out):
    """Text outside HTML blocks (or a plain/Markdown description): paragraphs, lines, '- ' lists."""
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    # a bold label in the middle of running text starts a new paragraph ("...Rwanda.<strong>Units:</strong> m")
    text = re.sub(r"(?<=[^\s\-*\u2022])[ \t]*(<(strong|b)>[^<]{1,80}:\s*</\2>|\*\*[^*\n]{1,80}:\*\*)",
                  r"\n\n\1", text)
    # a bold heading straight before a list ("<strong>Metadata summary</strong><ul>") is its own paragraph
    text = re.sub(r"(?<=\S)[ \t]*(<(strong|b)>[^<:]{1,80}</\2>)(?=\s*(?:<ul|<ol|\n|$))", r"\n\n\1\n\n", text)
    for para in re.split(r"\n\s*\n", text):
        lines = [l.strip() for l in para.split("\n") if re.sub(r"<[^>]+>", "", l).strip()]
        if not lines:
            continue
        if all(re.match(r"^[-*•]\s+", l) for l in lines):
            items = [x for x in (_desc_line(re.sub(r"^[-*•]\s+", "", l)) for l in lines) if x]
            if items:
                out.append({"type": "list", "items": items})
        else:
            got = [x for x in (_desc_line(l) for l in lines) if x]
            if got:
                out.append({"type": "p", "lines": got})



_DESC_ITEM = re.compile(r"^[-*\u2022]\s+(.*)$", re.S)
_DESC_RULE = re.compile(r"^(-{3,}|\*{3,}|_{3,})$")
_DESC_KEY = re.compile(r"^([A-Z][^:.\n]{1,48}):\s+(\S.*)$", re.S)


def _desc_tidy(blocks):
    """Collate's own Markdown editor saves '- item' lines and '---' as paragraphs:
    turn runs of '- ' lines into one list, drop rules, and read 'Label: text' list items."""
    out = []
    for b in blocks:
        if b["type"] == "p":
            for l in b["lines"]:
                whole = (f"{l['label']}: {l['text']}" if l["label"] and l["text"] else (l["label"] or l["text"] or "")).strip()
                if not l["label"] and _DESC_RULE.match(whole):
                    continue
                m = None if l["label"] else _DESC_ITEM.match(whole)
                if m:
                    item = {"label": None, "text": m.group(1).strip()}
                    if out and out[-1]["type"] == "list" and out[-1].get("_loose"):
                        out[-1]["items"].append(item)
                    else:
                        out.append({"type": "list", "items": [item], "_loose": True})
                elif out and out[-1]["type"] == "p" and out[-1].get("_from") is b:
                    out[-1]["lines"].append(l)
                else:
                    out.append({"type": "p", "lines": [l], "_from": b})
        else:
            out.append(dict(b))
    for b in out:
        b.pop("_from", None)
        b.pop("_loose", None)
        if b["type"] == "list":
            for it in b["items"]:
                m = None if it["label"] else _DESC_KEY.match(it["text"])
                if m:
                    it["label"], it["text"] = m.group(1).strip(), m.group(2).strip()
    return [b for b in out if (b["type"] == "list" and b["items"]) or (b["type"] == "p" and b["lines"])]

def _desc_blocks(value):
    """A description (HTML, plain text, Markdown or any mix) as plain-text blocks:
       [{type: 'p', lines: [{label, text}]}, {type: 'list', items: [{label, text}]}]"""
    src = value or ""
    if "&lt;" in src and "<" not in src:          # stored escaped
        src = html.unescape(src)
    out, pos = [], 0
    for m in _DESC_BLOCK.finditer(src):
        _desc_loose(src[pos:m.start()], out)
        kind, body = m.group(1).lower(), m.group(2)
        if kind in ("ul", "ol"):
            items = [x for x in (_desc_line(li) for li in re.findall(r"<li[^>]*>(.*?)</li\s*>", body, flags=re.S | re.I)) if x]
            if items:
                out.append({"type": "list", "items": items})
        elif kind.startswith("h"):
            t = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", body))).strip()
            if t:
                out.append({"type": "p", "lines": [{"label": t, "text": ""}]})
        else:
            parts = re.split(r"(?i)<br\s*/?>|\n", body)
            got = [x for x in (_desc_line(p) for p in parts) if x]
            if got:
                out.append({"type": "p", "lines": got})
        pos = m.end()
    _desc_loose(src[pos:], out)
    return _desc_tidy(out)


_blocks = _desc_blocks          # name used elsewhere in this file


def _summary(text):
    """First paragraph only - for cards and slides."""
    b = _blocks(text)
    # the first real paragraph: skip headings (a lone bold/heading line with no text)
    first = next((x for x in b if x["type"] == "p" and any(l["text"] for l in x["lines"])), None)
    if not first:
        return _plain(text)
    plain = [l["text"] for l in first["lines"] if not l["label"]]
    return " ".join(plain or [l["text"] for l in first["lines"]])


def _om(path, params=None):
    try:
        r = requests.get(f"{OM}/{path.lstrip('/')}", params=params, timeout=40,
                         headers={"Authorization": f"Bearer {OM_TOKEN}"})
    except requests.RequestException:
        raise HTTPException(502, "The data catalogue is not reachable right now. Please try again shortly.")
    if r.status_code in (401, 403):
        raise HTTPException(502, "The data catalogue refused the portal's token (check OM_TOKEN).")
    if r.status_code == 404:
        raise HTTPException(404, "Not found in the catalogue.")
    r.raise_for_status()
    return r.json()


# Dataset pages read the table from the catalogue each time (so a dataset hidden internally
# disappears quickly). Visitors switch tabs and come back a lot, so the same read is kept for a
# short while: PUBLIC_DETAIL_CACHE_SECONDS (default 60, 0 = off).
DETAIL_CACHE_SECONDS = int(os.environ.get("PUBLIC_DETAIL_CACHE_SECONDS") or "60")
_om_recent = {}
_om_recent_lock = threading.Lock()


def _om_cached(path, params=None):
    if DETAIL_CACHE_SECONDS <= 0:
        return _om(path, params)
    key = (path, json.dumps(params or {}, sort_keys=True))
    with _om_recent_lock:
        hit = _om_recent.get(key)
        if hit and time.time() - hit[0] < DETAIL_CACHE_SECONDS:
            return hit[1]
    data = _om(path, params)
    with _om_recent_lock:
        if len(_om_recent) > 500:
            _om_recent.clear()
        _om_recent[key] = (time.time(), data)
    return data


def _later(fn, *args, **kw):
    """Send e-mail in the background: the person gets their answer at once, even when the mail
    server is slow or unreachable (the result is printed in the server log)."""
    threading.Thread(target=lambda: fn(*args, **kw), daemon=True).start()


def _theme(tags):
    for t in tags:
        if t.startswith("Theme."):
            return t.split(".", 1)[1]
    return "Other"


# "View More Metadata" shows ONLY the table-level custom properties in
# dataset_package.PUBLIC_TABLE_FIELDS (Spatial extent, Published, Credits, Kind, ...), under
# their display names. Column-level metadata is on each column's "Details".
META_GROUPS = ["General", "Dates", "Use & licence", "Coverage", "Spatial", "Quality & lineage", "Other"]
_CONFIRM_RX = access.dataset_package.CONFIRM_RX


# The custom property definitions in Collate (Settings > Custom Properties > Table / Column):
# their display name and description, so the public portal labels each property exactly as the
# internal catalogue does. Read once every 10 minutes; without them the labels above are used.
_DEFS = {"at": 0, "table": {}, "tableColumn": {}}
_DEFS_LOCK = threading.Lock()


def _prop_defs(entity="table"):
    with _DEFS_LOCK:
        if time.time() - _DEFS["at"] < 600:
            return _DEFS[entity]
    out = {}
    for name in ("table", "tableColumn"):
        try:
            props = _om(f"metadata/types/name/{name}", {"fields": "customProperties"}).get("customProperties") or []
        except Exception:                              # noqa: BLE001 - no definitions: fall back to our labels
            props = []
        out[name] = {p["name"]: {"label": (p.get("displayName") or "").strip(),
                                 "hint": _plain(p.get("description")), "order": i}
                     for i, p in enumerate(props) if p.get("name")}
    with _DEFS_LOCK:
        _DEFS.update(at=time.time(), **out)
        return _DEFS[entity]


def _meta_label(key, defs=None):
    d = (defs or {}).get(key) or {}
    if key not in access.dataset_package.FIELD_LABEL and d.get("label") and d["label"] != key:
        return d["label"]                                   # a column property: its display name in Collate
    return access.dataset_package.key_label(key)


_GROUP_HINTS = [("Coverage", r"extent|region|admin|bbox|bounding|coverage|temporal|period|start|end"),
                ("Spatial", r"crs|coordinate|reference ?system|geometry|resolution|scale|projection|epsg|record ?count"),
                ("Quality & lineage", r"method|lineage|quality|accuracy|validation|source ?imagery|standard|created|modified"),
                ("General", r"provider|summary|title|version|format|frequency|licen|terms|credit|keyword|tag|type|purpose|theme")]


def _meta_group(key, label):
    text = f"{re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', key)} {label}".lower()
    return next((g for g, rx in _GROUP_HINTS if re.search(rx, text)), "Other")


def _public_metadata(ext, entity="table"):
    """[{key, label, value, group, hint}] for the Metadata tab.
    table: only the fields of dataset_package.PUBLIC_TABLE_FIELDS, by display name, in that order.
    column: every column property that is safe for the public (shown under the column's Details)."""
    D = access.dataset_package
    try:
        defs = _prop_defs(entity) if ext else {}
    except Exception:                                             # noqa: BLE001
        defs = {}
    if entity == "table":
        return [dict(f, hint=(defs.get(f["key"]) or {}).get("hint") or None) for f in D.public_fields(ext)]
    props = D.public_properties(ext, allow_list=False)
    out = [{"key": k, "label": _meta_label(k, defs), "value": D.clean_value(k, v),
            "group": None, "hint": (defs.get(k) or {}).get("hint") or None} for k, v in props.items()]
    for p in out:
        p["group"] = _meta_group(p["key"], p["label"])
    out = [p for p in out if p["value"]]
    out.sort(key=lambda p: ((defs.get(p["key"]) or {}).get("order", 999), p["label"]))
    return out


def _norm(text):
    t = re.sub(r"(?i)<\s*(/p|/div|/li|/h\d|br\s*/?|/td|/th)\s*>", " ", str(text or ""))
    t = _plain(t).lower().replace("\u2014", "-").replace("\u2013", "-")
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def _without_description_repeats(props, description):
    """Drop properties the dataset description already states (e.g. "Data provider: RURA" or a
    Methodology paragraph pasted in both places), so the Metadata tab never says a thing twice."""
    desc = _norm(description)
    if not desc:
        return props
    words = set(desc.split())
    out = []
    for p in props:
        v = _norm(p["value"])
        if not v:
            continue
        if len(v) >= 3 and f" {v} " in f" {desc} ":                 # the value appears word for word
            continue
        vw = v.split()
        if len(vw) >= 6 and sum(w in words for w in vw) / len(vw) >= 0.85:   # a long text mostly repeated
            continue
        out.append(p)
    return out


def publish_report(only_public=True):
    """Every dataset marked Public internally, and whether the portal shows it (and why not)."""
    lines, n_pub, n_hidden = [], 0, 0
    for schema in (PUBLIC_SCHEMAS or [None]):
        after = None
        while True:
            params = {"limit": 200, "fields": "tags,extension"}
            if schema:
                params["databaseSchema"] = schema
            if after:
                params["after"] = after
            page = _om("tables", params)
            for t in page.get("data", []):
                signals = access.public_signals(t)
                if only_public and not signals:
                    continue
                why = publish_blocker(t)
                if why is None:
                    n_pub += 1
                    lines.append(f"  PUBLISHED  {t['fullyQualifiedName']}")
                else:
                    n_hidden += 1
                    lines.append(f"  HIDDEN     {t['fullyQualifiedName']}\n             why: {why}"
                                 + (f"   (marked Public by: {', '.join(signals)})" if signals else ""))
            after = page.get("paging", {}).get("after")
            if not after:
                break
    rows = internal_status()
    src = (f"internal catalogue {INTERNAL_CATALOGUE_URL}" if rows is not None else
           f"this portal's own rules (internal catalogue {'not set' if not INTERNAL_CATALOGUE_URL else 'NOT REACHABLE: ' + str(_internal['error'])})")
    head = [f"Accessibility read from: {src}",
            f"Datasets marked Public internally: {n_pub + n_hidden}   published: {n_pub}   hidden: {n_hidden}",
            f"(sources read: {', '.join(PUBLIC_SCHEMAS) if PUBLIC_SCHEMAS else 'all'})", ""]
    return "\n".join(head + lines)


def metadata_report(fqn):
    """Every custom property of a dataset and whether the public portal shows it (for the
    "show-metadata" command, so a steward can see at once why something is or is not public)."""
    t = _om(f"tables/name/{requests.utils.quote(fqn, safe='')}", {"fields": "tags,extension,columns"})
    ext = t.get("extension") or {}
    shown = {p["key"]: p for p in _public_metadata(ext)}
    lines = [f"Dataset: {t.get('displayName') or t['name']}  ({fqn})",
             f"Public portal: {'PUBLISHED' if publish_blocker(t) is None else 'HIDDEN - ' + publish_blocker(t)}",
             f"Marked Public by: {', '.join(access.public_signals(t)) or 'nothing'}",
             f"Custom properties in the catalogue: {len(ext)}   shown publicly: {len(shown)}", ""]
    for k, v in ext.items():
        if k in shown:
            lines.append(f"  SHOWN   {shown[k]['label']}: {shown[k]['value'][:90]}")
        else:
            why = ("private / internal field" if k not in access.dataset_package.public_properties({k: v})
                   else "empty, placeholder or duplicate")
            lines.append(f"  hidden  {k}  ({why})")
    hide = access.hidden_columns(t)
    cols = t.get("columns") or []
    lines += ["", f"Columns: {len(cols)}   shared publicly: {len(cols) - len(hide)}   (PUBLIC_COLUMN_RULE={access.COLUMN_RULE})"]
    lines += [f"  {'SHARED ' if c['name'] not in hide else 'hidden '} {c['name']}" for c in cols]
    return "\n".join(lines)


# Column details for the Metadata tab: public tags, constraint, length, column custom
# properties and (for datasets that are not restricted) the profiler's summary statistics.
_HIDDEN_TAG_RX = re.compile(r"^(PII|Tier)\.|sensitive|internal|confidential|restricted", re.I)
_PROFILE_KEYS = [("valuesCount", "Values"), ("nullCount", "Empty values"), ("nullProportion", "Empty (share)"),
                 ("distinctCount", "Distinct values"), ("uniqueCount", "Unique values"),
                 ("min", "Minimum"), ("max", "Maximum"), ("mean", "Mean"),
                 ("minLength", "Shortest text"), ("maxLength", "Longest text")]


def _fmt_stat(key, v):
    if isinstance(v, bool) or v is None:
        return None
    if key == "nullProportion" and isinstance(v, (int, float)):
        return f"{v * 100:.1f}%"
    if isinstance(v, float):
        return f"{v:,.4f}".rstrip("0").rstrip(".")
    if isinstance(v, int):
        return f"{v:,}"
    return _plain(str(v))[:120] or None


def _glossary(entity):
    """Glossary terms on a table or column, with the description their tag label carries."""
    return [{"name": g.get("displayName") or g.get("name") or g["tagFQN"].rsplit(".", 1)[-1], "fqn": g["tagFQN"],
             "description": _CONFIRM_RX.sub("", _plain(g.get("description")))[:600]}
            for g in (entity or {}).get("tags") or [] if g.get("source") == "Glossary" and g.get("tagFQN")]


def _column_detail(c, restricted=False):
    tags = [g.get("tagFQN", "") for g in c.get("tags") or [] if g.get("source") != "Glossary"]
    out = {
        "name": c["name"],
        "displayName": c.get("displayName") if c.get("displayName") not in (None, "", c["name"]) else None,
        "type": c.get("dataTypeDisplay") or c.get("dataType"),
        "description": _plain(c.get("description")),
        "constraint": (c.get("constraint") or "").replace("_", " ").title() or None,
        "dataLength": c.get("dataLength") if (c.get("dataLength") or 0) > 1 else None,
        "tags": list(dict.fromkeys(t.rsplit(".", 1)[-1] for t in tags if t and not _HIDDEN_TAG_RX.search(t))),
        "glossary": _glossary(c),
        "properties": _public_metadata(c.get("extension"), "tableColumn"),
    }
    prof = c.get("profile") or {}
    stats = []
    for k, label in _PROFILE_KEYS:
        if restricted and k in ("min", "max", "mean"):            # no values from restricted data
            continue
        v = _fmt_stat(k, prof.get(k))
        if v is not None:
            stats.append({"label": label, "value": v})
    out["stats"] = stats
    return out


def _provider(ext):
    """The institution that supplies the data: the dataProvider custom property (framework),
    else the older provider property. Not the owner - that is who is accountable inside RSA."""
    for key in ("dataProvider", "provider"):
        v = (ext or {}).get(key)
        if isinstance(v, list):
            v = v[0] if v else None
        if v and _plain(str(v)):
            return _plain(str(v))
    return None


# GeoHub layers are published only when they are ALSO shared with Everyone on GeoHub, or classified
# Public in the catalogue (besides isReady = Yes and no hiding classification). PUBLIC_REQUIRE_ARCGIS_PUBLIC lists the ArcGIS
# organisations this applies to (default geohub; "disa,geohub" for both; empty to switch off).
REQUIRE_ARCGIS_PUBLIC = {s.strip().lower() for s in os.environ.get(
    "PUBLIC_REQUIRE_ARCGIS_PUBLIC", "geohub").split(",") if s.strip()}


# A data steward's explicit decision overrides the GeoHub sharing: a dataset classified
# Data Classification.Public (any classification's tag named in PUBLIC_APPROVED_LABELS) and set
# isReady = Yes is published even when the GeoHub item is shared with the organisation only.
APPROVED_LABELS = {s.strip().lower() for s in os.environ.get("PUBLIC_APPROVED_LABELS", "Public").split(",") if s.strip()}


def approved_public(t):
    """Marked Public in the internal catalogue: a classification tag (Data Classification.Public,
    RSA_Access.Public ...) or an access-level custom property ("Classification level" = Public)."""
    return bool(access.public_signals(t))


def _arcgis_not_public(t):
    ext = t.get("extension") or {}
    if not REQUIRE_ARCGIS_PUBLIC or not (ext.get("agolItemId") or ext.get("agolUrl")) or approved_public(t):
        return False
    try:
        import arcgis_sources
        if arcgis_sources.for_table(t).key not in REQUIRE_ARCGIS_PUBLIC:
            return False
    except Exception:                                      # noqa: BLE001
        return False
    v = ext.get("agolSharing")
    v = (v[0] if v else "") if isinstance(v, list) else (v or "")
    return str(v).lower() != "public"


_internal = {"at": 0, "rows": None, "error": None}
_internal_lock = threading.Lock()


def internal_status():
    """{fqn: row} from the internal catalogue's /explore (public status, classification tags, isReady),
    cached for INTERNAL_CACHE_SECONDS. None when not configured or not reachable (the last good copy
    is kept for 10 minutes, so a short outage changes nothing)."""
    if not INTERNAL_CATALOGUE_URL:
        return None
    with _internal_lock:
        if time.time() - _internal["at"] < INTERNAL_CACHE_SECONDS and _internal["rows"] is not None:
            return _internal["rows"]
    headers = {"Accept": "application/json"}
    if GEOHUB_SERVICE_KEY:
        headers["X-GeoHub-Service"] = GEOHUB_SERVICE_KEY
    try:
        r = requests.get(f"{INTERNAL_CATALOGUE_URL}/explore", params={"limit": 5000}, headers=headers, timeout=40)
        r.raise_for_status()
        rows = {x["fqn"]: x for x in (r.json().get("tables") or []) if x.get("fqn")}
        with _internal_lock:
            _internal.update(at=time.time(), rows=rows, error=None)
        return rows
    except Exception as e:                                # noqa: BLE001
        msg = f"{type(e).__name__}: {getattr(getattr(e, 'response', None), 'status_code', '') or e}"
        with _internal_lock:
            _internal["error"] = msg
            if _internal["rows"] is not None and time.time() - _internal["at"] < 600:
                return _internal["rows"]
        print("public_api: internal catalogue not reachable -", msg, "- using this portal's own rules")
        return None


def _level_from_tags(tags):
    """"Public" / "Internal" / ... from Data Classification.X or RSA_Access.X tag FQNs."""
    for x in tags or []:
        head, _, leaf = str(x).partition(".")
        if leaf and head.lower().replace(" ", "") in access.LEVEL_CLASSIFICATIONS:
            return leaf.rsplit(".", 1)[-1]
    return None


def access_info(t):
    """What the public page says about access: the classification and where the decision came from."""
    rows = internal_status()
    row = (rows or {}).get(t.get("fullyQualifiedName"))
    level = _level_from_tags([g.get("tagFQN") for g in t.get("tags") or []]) \
        or next((v.rsplit(".", 1)[-1] for _, v in access.level_properties(t.get("extension"))), None)
    return {"classification": level,
            "internalStatus": row.get("public") if row else None,
            "source": "GeoHub internal catalogue" if row else "catalogue tags and properties"}


def publish_blocker(t):
    """Why this table is NOT on the public portal (None = it is published). One rule for the
    list, the dataset page and every download. When the internal catalogue is reachable, its own
    verdict ("Public portal" in its Explore page) must be "Published" too."""
    rows = internal_status()
    if rows is not None:
        row = rows.get(t.get("fullyQualifiedName"))
        if row is None:
            return "not in the internal catalogue"
        if (row.get("public") or "Published") != "Published":
            return f"internal catalogue: {row['public']}"
    tags = {g.get("tagFQN") for g in t.get("tags") or []}
    if EXCLUDE_TAGS & tags:
        return "excluded tag"
    hidden = access.publicly_hidden(t)                    # Sensitive / Confidential / Internal ... or isReady = No
    if hidden:
        return hidden
    if REQUIRE_APPROVAL:
        return None if approved_public(t) else "not classified Public (no Public tag or Classification level)"
    return "GeoHub not public" if _arcgis_not_public(t) else None


def _is_raster_ext(t):
    """An image according to its ArcGIS properties (agolKind, agolGeometryType, /ImageServer URL)."""
    try:
        import data_package
        return data_package.ext_says_raster(t.get("extension"))
    except Exception:                                      # noqa: BLE001
        return False


def _shape(t):
    tags = [g["tagFQN"] for g in t.get("tags") or []]
    service = (t.get("service") or {})
    return {
        "fqn": t["fullyQualifiedName"], "name": t["name"],
        "title": t.get("displayName") or t["name"],
        "description": _plain(t.get("description")),
        "summary": _summary(t.get("description")),
        "theme": _theme(tags),
        # Whole-dataset data type from the "DataType" classification in Collate,
        # e.g. DataType.Point / Line / Polygon / Raster / Table. None if not tagged.
        "dataType": next((x.split(".", 1)[1] for x in tags if x.startswith("DataType.")),
                         "Raster" if _is_raster_ext(t) else None),
        "tags": [x for x in tags if not x.startswith(("Tier.", "Theme.", "DataType."))],
        "tier": next((x.split(".", 1)[1] for x in tags if x.startswith("Tier.")), None),
        "owners": [o.get("displayName") or o.get("name") for o in t.get("owners") or []],
        "source": source_label(service),
        "provider": _provider(t.get("extension")),
        "columns": len(t.get("columns") or []) - len(access.hidden_columns(t)),
        "updatedAt": t.get("updatedAt"),
        "restricted": any(x.startswith("Tier.Tier1") or x.endswith(".Sensitive") for x in tags),
        "arcgis": (service.get("name") or "").lower().startswith("arcgis") or bool((t.get("extension") or {}).get("agolItemId")),
        "_tags": tags,
    }


def catalogue():
    with _cache_lock:
        if time.time() - _cache["at"] < CACHE_SECONDS and _cache["rows"]:
            return _cache["rows"]
    try:
        rows = _load_catalogue()
    except HTTPException:
        with _cache_lock:
            if _cache["rows"]:                    # Collate down: keep serving the last good copy
                return _cache["rows"]
        raise
    with _cache_lock:
        _cache.update(at=time.time(), rows=rows)
    return rows


def _load_catalogue():
    rows = []
    for schema in (PUBLIC_SCHEMAS or [None]):
        after = None
        while True:
            params = {"limit": 200, "fields": "owners,tags,columns,extension"}
            if schema:
                params["databaseSchema"] = schema
            if after:
                params["after"] = after
            page = _om("tables", params)
            for t in page.get("data", []):
                row = _shape(t)
                # published only when classified Public internally, ready and without a hiding tag
                if publish_blocker(t) is None:
                    row["published"] = True              # the website trusts this server's verdict
                    rows.append(row)
            after = page.get("paging", {}).get("after")
            if not after:
                break
    return rows


def _guard(row, table):
    if row.get("granted"):                       # opened through the visitor's own approved access
        return
    """Collate is read again for every dataset page, so a dataset tagged Sensitive or set to
    isReady = No a moment ago disappears at once - from that page and, by dropping the cached
    list, from the home page and search too - instead of after the cache expires."""
    if publish_blocker(table) is not None:
        with _cache_lock:
            _cache["rows"] = [r for r in _cache["rows"] if r["fqn"] != row["fqn"]]
        raise HTTPException(404, "That dataset is not published on this portal.")


def _viewer(authorization="", session=""):
    """The signed-in visitor, or None (never an error: most visitors are anonymous)."""
    auth = authorization or (f"Bearer {session}" if session else "")
    if not auth:
        return None
    try:
        return current_user(auth)
    except HTTPException:
        return None


def _granted(u, fqn):
    """Has this visitor a live approved request (API token or data request) for this dataset?"""
    if not u:
        return False
    now = time.time()
    for r in access.load()["requests"]:
        if (r.get("email") or "").lower() != u["email"].lower() or r.get("status") != "approved" or not r.get("token"):
            continue
        if r.get("expires") and r["expires"] < now:
            continue
        if r.get("dataset") == fqn or fqn in (r.get("datasets") or []):
            return True
    return False


_granted_rows = {}


def find(fqn, authorization="", session=""):
    """A published dataset; or, for a visitor whose request for it was approved, a dataset that is
    not published on the portal (e.g. from GeoHub Enterprise): they can open its page, preview it,
    see it on the map and download it. Nobody else sees it."""
    fqn = public_ids.resolve(unquote(unquote(fqn)))
    for r in catalogue():
        if r["fqn"] == fqn:
            return r
    if _granted(_viewer(authorization, session), fqn):
        hit = _granted_rows.get(fqn)
        if not hit or time.time() - hit[0] > CACHE_SECONDS:
            try:
                t = _om(f"tables/name/{requests.utils.quote(fqn, safe='')}",
                        {"fields": "owners,tags,columns,extension"})
            except HTTPException:
                raise HTTPException(404, "That dataset could not be found in the catalogue.")
            # shown to this visitor like a published dataset: page, preview, map and download
            hit = (time.time(), {**_shape(t), "granted": True, "published": True})
            _granted_rows[fqn] = hit
        return hit[1]
    raise HTTPException(404, "That dataset is not published on this portal.")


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
PAGE_CACHE_SECONDS = int(os.environ.get("PUBLIC_MAP_PAGE_CACHE_SECONDS") or "600")


@app.get("/datasets/{fqn}/map/page")
def map_page(fqn: str, request: Request, after: str = "", limit: int = 10000,
             authorization: str = Header(default=""), session: str = ""):
    """{type: FeatureCollection, features, numberMatched (all features, when known), next (pass it
    as ?after= for the following page, null on the last page), fields}"""
    import gzip
    row = find(fqn, authorization, session)
    if row["restricted"] and not row.get("granted"):
        raise HTTPException(403, "The map is not shown for restricted datasets.")
    table = access.om_table(row["fqn"])
    _guard(row, table)
    if access.dataset_package.is_raster(table):
        raise HTTPException(409, "This dataset is an image; it has no features.")
    mr = sys.modules.get("map_routes")
    if mr is None:
        raise HTTPException(404, "Map pages are not available on this server; use /map.")
    limit = max(1, min(limit, MAP_PAGE_MAX))
    hidden = set(access.hidden_columns(table))
    fields = [c["name"] for c in table.get("columns") or []
              if (c.get("dataType") or "").upper() not in NON_ATTRIBUTE_TYPES
              and c["name"].lower() not in access.GEOM_NAMES and c["name"] not in hidden][:MAP_FIELDS]
    key = (row["fqn"], after, limit, tuple(fields))
    with _page_lock:
        hit = _page_cache.get(key)
    if hit and time.time() - hit[0] < PAGE_CACHE_SECONDS:
        gz = hit[1]
    else:
        res = mr.map_features_page(request, row["fqn"], after=after, limit=limit)
        body = res.body
        if (res.headers.get("content-encoding") or "") == "gzip":
            body = gzip.decompress(body)
        page = json.loads(body)
        keep = set(fields)
        feats = []
        for f in page.get("features") or []:
            if not f.get("geometry"):
                continue
            props = f.get("properties") or {}
            feats.append({"type": "Feature", "geometry": f["geometry"],
                          "properties": {k: v for k, v in props.items() if k in keep}})
        out = {"type": "FeatureCollection", "features": feats, "fields": fields,
               "numberMatched": page.get("numberMatched"), "next": page.get("next")}
        gz = gzip.compress(json.dumps(out, separators=(",", ":")).encode(), 5)
        with _page_lock:
            if len(_page_cache) > 40:
                _page_cache.pop(next(iter(_page_cache)))
            _page_cache[key] = (time.time(), gz)
    from fastapi.responses import Response
    if "gzip" in (request.headers.get("accept-encoding") or ""):
        return Response(gz, media_type="application/json",
                        headers={"Content-Encoding": "gzip", "Cache-Control": "private, max-age=300"})
    return Response(gzip.decompress(gz), media_type="application/json",
                    headers={"Cache-Control": "private, max-age=300"})


_raster_cache = {}
_raster_lock = threading.Lock()
RASTER_CACHE_SECONDS = int(os.environ.get("RASTER_PREVIEW_CACHE_SECONDS", "3600"))


@app.get("/datasets/{fqn}/raster")
def raster_layer(fqn: str, authorization: str = Header(default=""), session: str = ""):
    """A light GeoTIFF (at most RASTER_PREVIEW_MAX_PX on its longest side, original pixel values,
    all bands) of an image dataset. The portal map reads it in the browser, like ArcGIS Pro reads
    a .tif: bands, colour stretch and pixel values on click. The full image is the signed-in download."""
    import data_package
    from fastapi.responses import Response
    row = find(fqn, authorization, session)
    if row["restricted"] and not row.get("granted"):
        raise HTTPException(403, "The map is not shown for restricted datasets.")
    table = access.om_table(row["fqn"])
    _guard(row, table)
    if not access.dataset_package.is_raster(table):
        raise HTTPException(404, "This dataset is not an image; its features are at /map.")
    with _raster_lock:
        hit = _raster_cache.get(row["fqn"])
    if not hit or time.time() - hit[0] > RASTER_CACHE_SECONDS:
        try:
            blob = data_package.raster_preview(table)
        except data_package.PackageError as e:
            raise HTTPException(503, f"The image could not be prepared for the map: {e}")
        hit = (time.time(), blob)
        with _raster_lock:
            if len(_raster_cache) >= 6:
                _raster_cache.pop(next(iter(_raster_cache)))
            _raster_cache[row["fqn"]] = hit
    name = row["fqn"].split(".")[-1]
    return Response(hit[1], media_type="image/tiff",
                    headers={"Content-Disposition": f'inline; filename="{name}_preview.tif"',
                             "Cache-Control": "public, max-age=600"})


@app.get("/stats/top")
def stats_top(n: int = 10):
    """The most viewed and the most downloaded published datasets (for the internal dashboard's
    charts). Only published datasets, and only the figures their cards already show."""
    n = max(1, min(int(n or 10), 30))
    rows = _with_stats(catalogue())
    pick = lambda key: [{"fqn": r["fqn"], "title": r["title"], "theme": r["theme"],
                         "views": r["views"], "downloads": r["downloads"]}
                        for r in sorted(rows, key=lambda r: (-r[key], r["title"])) if r[key] > 0][:n]
    return {"viewed": pick("views"), "downloaded": pick("downloads"),
            "totals": {"datasets": len(rows), "views": sum(r["views"] for r in rows),
                       "downloads": sum(r["downloads"] for r in rows)},
            "at": time.strftime("%Y-%m-%d %H:%M")}


@app.post("/datasets/{fqn}/view")
def view(fqn: str, payload: dict = Body(default={}), x_forwarded_for: str = Header(default=""),
         authorization: str = Header(default="")):
    row = find(fqn, authorization)
    # every visit counts (or one per visitor per PUBLIC_VIEW_WINDOW seconds, if set)
    bucket = int(time.time() // VIEW_WINDOW) if VIEW_WINDOW > 0 else secrets.token_hex(8)
    visitor = hashlib.sha256((str(payload.get("visitor") or "") + "|" + (x_forwarded_for or "") +
                              f"|{bucket}").encode()).hexdigest()[:24]
    try:
        query("INSERT INTO dataset_views (fqn, visitor) VALUES (%s, %s) ON CONFLICT DO NOTHING",
              (row["fqn"], visitor))
    except HTTPException:
        pass                                   # counting must never break the page
    return {"views": _counts("dataset_views", row["fqn"])}


@app.post("/datasets/{fqn}/share")
def share(fqn: str, payload: dict = Body(default={}), authorization: str = Header(default="")):
    row = find(fqn, authorization)
    platform = str(payload.get("platform") or "link")[:20]
    try:
        query("INSERT INTO dataset_shares (fqn, platform) VALUES (%s, %s)", (row["fqn"], platform))
    except HTTPException:
        pass
    return {"shares": _counts("dataset_shares", row["fqn"])}


# ================================================================== accounts
_fails = {}


SIGNUP_CODE_DIGITS = max(4, min(8, int(os.environ.get("SIGNUP_CODE_DIGITS", "6"))))
SIGNUP_CODE_MINUTES = int(os.environ.get("SIGNUP_CODE_MINUTES", "10"))
SIGNUP_RESEND_SECONDS = int(os.environ.get("SIGNUP_RESEND_SECONDS", "60"))
SIGNUP_MAX_TRIES = 5          # wrong codes before the code is cancelled
SIGNUP_MAX_SENDS = 5          # codes per email address per sign-up


def _signup_form(payload):
    """The sign-up form, checked. Returns the clean values or raises 400 / 409."""
    first = (payload.get("firstName") or "").strip()
    last = (payload.get("lastName") or "").strip()
    email = (payload.get("email") or "").strip().lower()
    phone = re.sub(r"[\s-]", "", payload.get("phone") or "")
    org = (payload.get("organisation") or "").strip() or None
    pw = payload.get("password") or ""
    if not first or not last:
        raise HTTPException(400, "Enter your first and last name.")
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email) or len(email) > 254:
        raise HTTPException(400, "Enter a valid email address.")
    if not re.match(r"^\+?\d{9,15}$", phone):
        raise HTTPException(400, "Enter a valid phone number, e.g. +250788123456.")
    if not password_ok(pw):
        raise HTTPException(400, "Use 8-64 characters with an uppercase letter, a lowercase letter, "
                                 "a number and a special character.")
    if query("SELECT 1 AS x FROM public_users WHERE lower(email) = %s", (email,), one=True):
        raise HTTPException(409, "An account with this email already exists. Sign in instead.")
    return dict(first=first[:80], last=last[:80], email=email, phone=phone, org=(org or "")[:160] or None, pw=pw)


def _code_hash(email, code):
    return hmac.new(SECRET.encode() if isinstance(SECRET, str) else SECRET,
                    f"signup|{email}|{code}".encode(), hashlib.sha256).hexdigest()


def _send_code(email, first, code):
    """Email the code. Without a mail server (a PC test) it is printed in the API window."""
    if not mailer:
        print(f"[auth] sign-up code for {email}: {code}", file=sys.stderr)
        return
    spaced = " ".join(code)
    mailer.send(email, f"Rwanda Space Agency: your verification code {code}",
                f"Hello {first},\n\nYour Geospatial Data Portal verification code is: {code}\n\n"
                f"Enter it on the sign-up page to create your account. It works for {SIGNUP_CODE_MINUTES} minutes.\n\n"
                "If you did not try to create an account, ignore this email: nothing is created without the code.\n",
                mailer._wrap("Verify your email",
                             f"<p>Hello {html.escape(first)},</p><p>Enter this code on the sign-up page to create "
                             "your Geospatial Data Portal account:</p>"
                             f"<p style=\"font-size:30px;font-weight:700;letter-spacing:10px;color:#0B4F79;margin:18px 0\">{spaced}</p>"
                             f"<p style=\"color:#55636F;font-size:13px\">The code works for {SIGNUP_CODE_MINUTES} minutes. "
                             "If you did not try to create an account, ignore this email: nothing is created "
                             "without the code.</p>"))


def _new_code():
    return "".join(str(secrets.randbelow(10)) for _ in range(SIGNUP_CODE_DIGITS))


def _pending_info(email, row=None):
    return {"verify": True, "email": email, "digits": SIGNUP_CODE_DIGITS, "minutes": SIGNUP_CODE_MINUTES,
            "resendIn": SIGNUP_RESEND_SECONDS}


@app.post("/auth/signup")
@app.post("/auth/signup/start")
def signup(payload: dict = Body(...)):
    """Step 1 of 2: check the form and email a code. The account is created by /auth/signup/verify,
    so nobody can open an account with an email address they cannot read."""
    f = _signup_form(payload)
    old = query("SELECT sends, sent_at FROM pending_signups WHERE email = %s", (f["email"],), one=True)
    if old:
        wait = query("SELECT EXTRACT(EPOCH FROM (now() - sent_at)) AS s FROM pending_signups WHERE email = %s",
                     (f["email"],), one=True)
        if wait and float(wait["s"]) < SIGNUP_RESEND_SECONDS:
            raise HTTPException(429, f"A code was just sent to {f['email']}. Wait a minute before asking for another.")
        if int(old["sends"]) >= SIGNUP_MAX_SENDS and float(wait["s"]) < 3600:
            raise HTTPException(429, "Too many codes were sent to this address. Try again in an hour.")
    code = _new_code()
    sends = 1 if not old or float(wait["s"]) >= 3600 else int(old["sends"]) + 1
    query("""INSERT INTO pending_signups (email, first_name, last_name, phone, organisation, password_hash,
                                         code_hash, expires_at, attempts, sends, sent_at)
             VALUES (%s, %s, %s, %s, %s, %s, %s, now() + (%s * interval '1 minute'), 0, %s, now())
             ON CONFLICT (email) DO UPDATE SET first_name = EXCLUDED.first_name, last_name = EXCLUDED.last_name,
                 phone = EXCLUDED.phone, organisation = EXCLUDED.organisation, password_hash = EXCLUDED.password_hash,
                 code_hash = EXCLUDED.code_hash, expires_at = EXCLUDED.expires_at, attempts = 0,
                 sends = EXCLUDED.sends, sent_at = now()""",
          (f["email"], f["first"], f["last"], f["phone"], f["org"], hash_password(f["pw"]),
           _code_hash(f["email"], code), SIGNUP_CODE_MINUTES, sends))
    _send_code(f["email"], f["first"], code)
    return _pending_info(f["email"])


@app.post("/auth/signup/resend")
def signup_resend(payload: dict = Body(...)):
    """A new code for a sign-up in progress (the old one stops working)."""
    email = (payload.get("email") or "").strip().lower()
    p = query("SELECT *, EXTRACT(EPOCH FROM (now() - sent_at)) AS age FROM pending_signups WHERE email = %s",
              (email,), one=True)
    if not p:
        raise HTTPException(404, "This sign-up has expired. Fill in the form again.")
    if float(p["age"]) < SIGNUP_RESEND_SECONDS:
        raise HTTPException(429, f"Wait {int(SIGNUP_RESEND_SECONDS - float(p['age'])) + 1} seconds before asking for a new code.")
    if int(p["sends"]) >= SIGNUP_MAX_SENDS and float(p["age"]) < 3600:
        raise HTTPException(429, "Too many codes were sent to this address. Try again in an hour.")
    code = _new_code()
    query("""UPDATE pending_signups SET code_hash = %s, expires_at = now() + (%s * interval '1 minute'),
             attempts = 0, sends = sends + 1, sent_at = now() WHERE email = %s""",
          (_code_hash(email, code), SIGNUP_CODE_MINUTES, email))
    _send_code(email, p["first_name"], code)
    return _pending_info(email)


@app.post("/auth/signup/verify")
def signup_verify(payload: dict = Body(...)):
    """Step 2 of 2: the right code creates the account and signs the visitor in."""
    email = (payload.get("email") or "").strip().lower()
    code = re.sub(r"\D", "", str(payload.get("code") or ""))
    p = query("SELECT *, (expires_at < now()) AS expired FROM pending_signups WHERE email = %s", (email,), one=True)
    if not p:
        raise HTTPException(404, "This sign-up has expired. Fill in the form again.")
    if p["expired"]:
        raise HTTPException(410, "This code has expired. Ask for a new code.")
    if int(p["attempts"]) >= SIGNUP_MAX_TRIES:
        raise HTTPException(429, "Too many wrong codes. Ask for a new code.")
    if len(code) != SIGNUP_CODE_DIGITS or not hmac.compare_digest(_code_hash(email, code), p["code_hash"]):
        query("UPDATE pending_signups SET attempts = attempts + 1 WHERE email = %s", (email,))
        left = SIGNUP_MAX_TRIES - int(p["attempts"]) - 1
        raise HTTPException(400, "That code is not correct." + (f" {left} attempt(s) left." if left > 0
                                                                  else " Ask for a new code."))
    if query("SELECT 1 AS x FROM public_users WHERE lower(email) = %s", (email,), one=True):
        query("DELETE FROM pending_signups WHERE email = %s", (email,))
        raise HTTPException(409, "An account with this email already exists. Sign in instead.")
    uid = secrets.token_hex(12)
    query("""INSERT INTO public_users (id, first_name, last_name, email, phone, organisation, password_hash)
             VALUES (%s, %s, %s, %s, %s, %s, %s)""",
          (uid, p["first_name"], p["last_name"], email, p["phone"], p["organisation"], p["password_hash"]))
    query("DELETE FROM pending_signups WHERE email = %s", (email,))
    query("DELETE FROM pending_signups WHERE expires_at < now() - interval '1 day'")   # tidy old ones
    u = query("SELECT * FROM public_users WHERE id = %s", (uid,), one=True)
    if mailer:                                   # in the background: a slow mail server never delays sign-up
        _later(mailer.send, email, "Welcome to the RSA Geospatial Data Portal",
               f"Hello {p['first_name']},\n\nYour account is ready. Browse datasets and request access from "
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
    if payload.get("acceptedTerms") is not True:          # ticked "I accept the terms of use"
        raise HTTPException(400, "Please accept the Terms of use and data disclaimer to continue.")
    db_ = access.load()
    if any(r["dataset"] == row["fqn"] and r["email"].lower() == u["email"].lower()
           and r.get("source") == "public"                 # an internal request is another portal's
           and r["status"] in ("pending", "approved") for r in db_["requests"]):
        raise HTTPException(409, "You already have a request for this dataset. See your profile.")
    entry = {
        "id": secrets.token_hex(6), "dataset": row["fqn"], "datasetTitle": row["title"],
        "name": f'{u["first_name"]} {u["last_name"]}', "email": u["email"], "phone": u["phone"],
        "organisation": u["organisation"] or "—", "usageType": usage, "purposes": purposes,
        "note": (payload.get("note") or "").strip()[:1000], "restricted": row["restricted"],
        "owners": row["owners"], "status": "pending", "requested": time.strftime("%Y-%m-%d %H:%M"),
        "token": None, "expires": None, "source": "public", "publicUserId": u["id"],
        # the email's buttons open this dataset on the portal; images get GeoTIFF links
        "portalUrl": (os.environ.get("PUBLIC_PORTAL_URL") or payload.get("portalUrl") or "").rstrip("/"),
        "dataKinds": {row["fqn"]: "raster" if row.get("dataType") == "Raster" else "other"},
        # proof of acceptance: which version of the terms, and when
        "termsAccepted": {"version": str(payload.get("termsVersion") or "")[:20], "at": time.strftime("%Y-%m-%d %H:%M")},
    }
    auto = AUTO_APPROVE and not entry["restricted"]
    if auto:                                     # public portal: approved at once, still revocable
        entry.update(status="approved", token=secrets.token_urlsafe(24), autoApproved=True,
                     approvedBy="Automatic (public portal)", approved=time.strftime("%Y-%m-%d %H:%M"),
                     expires=time.time() + ACCESS_DAYS * 86400 if ACCESS_DAYS else None)
    db_["requests"].insert(0, entry)
    access.save(db_)
    if mailer:
        _later(mailer.approved, dict(entry), ACCESS_DAYS, automatic=True) if auto else _later(mailer.request_received, dict(entry))
        emailed = {"sent": None, "queued": True}
    else:
        emailed = None
    return {"id": entry["id"], "status": entry["status"], "restricted": entry["restricted"],
            "token": entry["token"], "expires": entry["expires"], "emailed": emailed}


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
    emailed = None
    if mailer:
        _later(mailer.package_requested, [dict(entry)])
        emailed = {"sent": None, "queued": True}
    return {"reference": ref, "status": "pending", "dataRequested": entry["dataRequested"], "emailed": emailed}


@app.get("/me/access")
def my_access(authorization: str = Header(default="")):
    u = current_user(authorization)
    now = time.time()
    rows = []
    for r in access.load()["requests"]:
        if (r.get("email") or "").lower() != u["email"].lower():
            continue
        # only requests made on this portal: the same email may also request on the internal GeoHub
        if r.get("source") != "public" and r.get("publicUserId") != u.get("id"):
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



# ================================================================== map (same as the internal portal)
# "Visualize" of images uses the internal portal's map code (map_routes.py): what the dataset is
# (/geo/map/info: vector, raster or table, its bands), and the image itself as 256 px tiles
# (/geo/map/tile) or one picture (/geo/map/image, PostGIS rasters). Only these three routes are
# public, and only for a dataset the visitor may see: published (not restricted), or given to them.
# Features keep coming from /datasets/{fqn}/map, which leaves Sensitive columns out.
_seen = {}                                       # (session, fqn) -> (time, allowed)


def _map_guard(request: Request, authorization: str = Header(default="")):
    fqn = request.query_params.get("fqn") or ""
    session = request.query_params.get("session") or ""
    key = (authorization or session, fqn)
    hit = _seen.get(key)
    if hit and time.time() - hit[0] < 60:          # tiles come by the dozen: decide once a minute
        if not hit[1]:
            raise HTTPException(404, "That dataset is not published on this portal.")
        return
    try:
        row = find(fqn, authorization, session)
        ok = not row["restricted"] or bool(row.get("granted"))
    except HTTPException:
        ok = False
    if len(_seen) > 5000:
        _seen.clear()
    _seen[key] = (time.time(), ok)
    if not ok:
        raise HTTPException(404, "That dataset is not published on this portal.")


class _CatalogueShim:
    """What map_routes.py needs from the catalogue API, done with this server's Collate access."""
    @staticmethod
    def om(path, **params):
        return _om(path.lstrip("/"), params or None)


try:
    import map_routes
    from fastapi import APIRouter, Depends
    map_routes.bind(_CatalogueShim)
    _geo = APIRouter()
    for _r in map_routes.router.routes:
        if getattr(_r, "path", "") in ("/map/info", "/map/image", "/map/tile/{z}/{x}/{y}"):
            _geo.routes.append(_r)
    app.include_router(_geo, prefix="/geo", dependencies=[Depends(_map_guard)])
except Exception as _map_error:                    # noqa: BLE001 - the portal works without it
    print(f"[map] image maps are off: {type(_map_error).__name__}: {_map_error} "
          "(map_routes.py and raster_preview.py must be next to public_api.py; pip install numpy)",
          file=sys.stderr)


if __name__ == "__main__":
    # python public_api.py publish-report  - every dataset marked Public internally, shown or not and why
    if len(sys.argv) > 1 and sys.argv[1] == "publish-report":
        try:
            print(publish_report(only_public="--all" not in sys.argv))
        except HTTPException as e:
            sys.exit(f"FAILED: {e.detail}")
        sys.exit(0)
    # python public_api.py show-metadata <dataset FQN>  - which custom properties / columns are public
    if len(sys.argv) > 2 and sys.argv[1] == "show-metadata":
        try:
            print(metadata_report(sys.argv[2]))
        except HTTPException as e:
            sys.exit(f"FAILED: {e.detail}")
        sys.exit(0)
    if len(sys.argv) > 1 and sys.argv[1] == "init-db":
        target = re.sub(r"password=\S+", "password=***", os.environ.get("PUBLIC_DB_URL", "(PUBLIC_DB_URL not set)"))
        print(f"public_api.py {__file__}\nDatabase: {target}")
        try:
            init_db()
        except HTTPException as e:
            sys.exit(f"FAILED: {e.detail}")
        print("Tables ready: public_users, dataset_views, dataset_shares")
        if access._store_cfg() is not None:
            access.load()
            print("Data request tables ready:", access.store_label())
        # phpPgAdmin logs in as the cPanel user (e.g. wheercwd), not as the portal's own database
        # user, so it gets "permission denied for relation ..." until the owner grants it access:
        #   python public_api.py init-db --grant wheercwd
        if "--grant" in sys.argv:
            role = sys.argv[sys.argv.index("--grant") + 1] if len(sys.argv) > sys.argv.index("--grant") + 1 else ""
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", role):
                sys.exit("--grant needs a database user name, e.g. --grant wheercwd")
            conn = db()
            try:
                cur = conn.cursor()
                cur.execute(f'GRANT USAGE ON SCHEMA public TO "{role}"')
                cur.execute(f'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO "{role}"')
                cur.execute(f'GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO "{role}"')
                # tables created later (chat history, data requests ...) too
                cur.execute(f'ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO "{role}"')
                cur.execute(f'ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO "{role}"')
                if hasattr(conn, "commit"):
                    conn.commit()
                print(f"{role} can now read and edit every portal table (phpPgAdmin).")
            finally:
                conn.close()
    else:
        import uvicorn
        if mailer:
            print(mailer.check())
            print("new-request alerts go to:", ", ".join(mailer.admin_emails()) or "(nobody: set GEOHUB_TEAM)")
        uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PUBLIC_PORT", "8040")))
