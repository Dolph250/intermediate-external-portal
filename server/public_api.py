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
import rwanda_time  # noqa: F401  (first: every time below is Rwanda time)
import importlib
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
from portal_settings import DATA, DB_URL, TOKEN_DAYS  # noqa: E402  shared with portal_db / portal_auth
CACHE_SECONDS = int(os.environ.get("PUBLIC_CACHE_SECONDS", "30"))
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


# ---------------------------------------------------------------- sections in their own files
# Most of this service lives in public_*.py, one file per section. Each is imported where its code
# used to be (so its routes register in the same order), and every name it defines is re-exported here, so
# public_api.<name> still works for the modules that use it.
# Started directly (python public_api.py) this module is "__main__"; registering it under its own name
# too means the sections, which import from public_api, get this same module, not a copy.
sys.modules.setdefault("public_api", sys.modules[__name__])
_SECTIONS = []      # section modules imported below, in order


def _wire():
    """Give each section the names it lists in LATE: things defined further down this file or in a
    later section. Called after every section import and once at the end, so a section always sees
    what public_api itself would see at that point."""
    g = globals()
    for m in _SECTIONS:
        for n in getattr(m, "LATE", ()):
            if n in g:
                setattr(m, n, g[n])


def _section(name):
    """Import one section here (its routes register now), re-export its names, wire."""
    m = importlib.import_module(name)
    if not hasattr(m, "__all__"):       # the section was imported first and is only half loaded
        raise ImportError(f"import public_api before {name}: public_api loads the sections")
    _SECTIONS.append(m)
    globals().update({n: getattr(m, n) for n in m.__all__ if hasattr(m, n)})   # some exist only with a flag
    _wire()

_section("public_names")
from public_names import PublicNames  # noqa: E402  (used below)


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


# ================================================================== database  (portal_db.py)
from portal_db import SCHEMA_SQL, db, ensure_schema, init_db, query  # noqa: E402,F401


# ================================================================== passwords + tokens  (portal_auth.py)
from portal_auth import (  # noqa: E402
    SECRET, _b64, _secret, _unb64, check_password, current_user, hash_password, make_token, password_ok,
    public_user,
)

_section("public_catalogue")
from public_catalogue import metadata_report, publish_report  # noqa: E402  (used below)


_section("public_status")


_section("public_usage")


_section("public_requests")
from public_requests import _CatalogueShim, _map_guard  # noqa: E402  (used below)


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


_wire()   # every section now sees the final names (see _wire)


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
