#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""parking.wheelsgaming.com entry point.

  /                         SmartPark Flask app (unchanged)
  /geohub                   read-only Collate proxy        geohub_test/main.py
  /geohub/catalogue         full portal API (OM + ArcGIS)  geohub_test/catalogue_api.py
  /geohub/access            data-access requests/tokens    geohub_test/access_api.py
  /geohub/maps              map layers, no LLM             geohub_test/maps_api.py
  /geohub/assistant         "Ask the data" (GPT + free)    assistant_api.py

Settings come from ~/.geohub.env. Catalogue, access and maps need the
X-GeoHub-Key header (or ?key=) except for a few public routes listed below.
If any GeoHub part fails to start, only that part returns 503.
"""
import rwanda_time  # noqa: F401  (first: every time below is Rwanda time)
import hmac
import json
import os
import sys
import traceback
from urllib.parse import parse_qs

# The server's console is ASCII-only: printing a name with an em dash or an accent ("—", "é")
# raised UnicodeEncodeError and broke the request. Log in UTF-8, never fail on a character.
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    except Exception:                       # noqa: BLE001 - some hosts replace the streams
        pass

project_home = os.path.dirname(os.path.abspath(__file__))
if project_home not in sys.path:
    sys.path.insert(0, project_home)

for site in (
    "~/virtualenv/parking.wheelsgaming.com/3.10/lib/python3.10/site-packages",
    "~/virtualenv/parking.wheelsgaming.com/3.10/lib64/python3.10/site-packages",
):
    site = os.path.expanduser(site)
    if os.path.isdir(site) and site not in sys.path:
        sys.path.insert(0, site)
for site in (
    "~/geohub-venv/lib/python3.10/site-packages",
    "~/geohub-venv/lib64/python3.10/site-packages",
    os.path.join(project_home, "geohub_test"),        # so access_api can `import mailer`
):
    site = os.path.expanduser(site)
    if os.path.isdir(site) and site not in sys.path:
        sys.path.append(site)


# ---------------------------------------------------------------- settings
def _load_env(path="~/.geohub.env"):
    path = os.path.expanduser(path)
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as fh:
        for raw in fh:
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            v = v.strip().strip('"').strip("'")
            if v.startswith("~/"):
                v = os.path.expanduser(v)
            os.environ.setdefault(k.strip(), v)


_load_env()
os.makedirs(os.path.expanduser(os.environ.get("GEOHUB_DATA", "~/geohub_data")), exist_ok=True)
GEOHUB_KEY = os.environ.get("GEOHUB_KEY", "")

# ---------------------------------------------------------------- parking
from app import app as parking_app  # noqa: E402


# ---------------------------------------------------------------- geohub
# a2wsgi runs its event loop in a thread; LiteSpeed forks workers after loading
# this file, so each bridge is built inside the worker on first use (per PID).
def _load(module, attr="app"):
    try:
        mod = __import__(module, fromlist=[attr])
        return getattr(mod, attr), None
    except Exception:
        err = traceback.format_exc()
        sys.stderr.write(f"GeoHub part {module} failed to start:\n{err}")
        return None, err


def _bridge(asgi_app, error, label, wait_time=300):
    state = {"pid": None, "wsgi": None}

    def wsgi(environ, start_response):
        if error:
            start_response("503 Service Unavailable", [("Content-Type", "application/json")])
            return [('{"status":"error","detail":"GeoHub %s failed to start - see stderr.log"}'
                     % label).encode()]
        if state["pid"] != os.getpid():
            from a2wsgi import ASGIMiddleware
            state["wsgi"] = ASGIMiddleware(asgi_app, wait_time=wait_time)
            state["pid"] = os.getpid()
        return state["wsgi"](environ, start_response)
    return wsgi


# Routes anyone may call without the key (method, path or path-prefix ending in /)
PUBLIC = {
    "catalogue": [("GET", "/docs"), ("GET", "/openapi.json"), ("GET", "/portal-api/auth/health"),
                  # signing in must work before anyone has a session
                  ("POST", "/portal-api/auth/login"), ("POST", "/portal-api/auth/signup"),
                  ("POST", "/portal-api/auth/set-password"), ("POST", "/portal-api/auth/forgot-password"),
                  ("GET", "/portal-api/auth/reset-password"), ("POST", "/portal-api/auth/reset-password"),
                  ("GET", "/portal-api/auth/session"), ("POST", "/portal-api/auth/logout"),
                  # Sign in with GeoHub (auth_api decides: approved accounts only)
                  ("GET", "/portal-api/auth/geohub/config"), ("POST", "/portal-api/auth/geohub")],
    "access": [("POST", "/access/request"), ("GET", "/data/"), ("GET", "/package/"), ("GET", "/health"),
               ("GET", "/docs"), ("GET", "/openapi.json")],
    "maps": [("GET", "/health"), ("GET", "/docs"), ("GET", "/openapi.json")],
}


def _guard(app, label):
    rules = PUBLIC.get(label, [])

    def wsgi(environ, start_response):
        method = environ.get("REQUEST_METHOD", "GET")
        path = environ.get("PATH_INFO", "") or "/"
        if not GEOHUB_KEY or method == "OPTIONS":
            return app(environ, start_response)
        for m, p in rules:
            if method == m and (path == p or (p.endswith("/") and path.startswith(p))):
                return app(environ, start_response)
        given = environ.get("HTTP_X_GEOHUB_KEY") or \
            parse_qs(environ.get("QUERY_STRING", "")).get("key", [""])[0]
        # Either the shared key (scripts, tools) or a signed-in GeoHub session (the web app).
        # The key lives only in ~/.geohub.env on this server; the browser never needs it.
        if (given and hmac.compare_digest(given, GEOHUB_KEY)) or _signed_in(environ):
            # Key is right; now the signed-in person's role (auth_api.authorize).
            refused = _authorize(environ, label)
            if refused:
                status, message = refused
                start_response(f"{status} {'Unauthorized' if status == 401 else 'Forbidden'}", [
                    ("Content-Type", "application/json"),
                    ("Access-Control-Allow-Origin", environ.get("HTTP_ORIGIN") or "*"),
                    ("Access-Control-Allow-Credentials", "true"),
                    ("Access-Control-Allow-Headers", "*")])
                return [json.dumps({"detail": message}).encode()]
            return app(environ, start_response)
        start_response("401 Unauthorized", [
            ("Content-Type", "application/json"),
            ("Access-Control-Allow-Origin", environ.get("HTTP_ORIGIN") or "*"),
            ("Access-Control-Allow-Credentials", "true"),
            ("Access-Control-Allow-Headers", "*")])
        return [b'{"detail":"Please sign in to GeoHub (no session, and no valid X-GeoHub-Key)."}']
    return wsgi


_main, _main_err = _load("geohub_test.main")
_cat, _cat_err = _load("catalogue_api")
_auth, _auth_err = _load("auth_api")


def _signed_in(environ):
    """A valid GeoHub session (header, cookie or ?session= on download links)."""
    mod = sys.modules.get("auth_api")
    if mod is None or _auth_err:
        return False
    try:
        return bool(mod.session_from_environ(environ))
    except Exception:                                  # noqa: BLE001
        return False


def _authorize(environ, label):
    """Role check from auth_api. If sign-in failed to load, writes are refused."""
    mod = sys.modules.get("auth_api")
    if mod is not None and not _auth_err:
        return mod.authorize(environ, label)
    if environ.get("REQUEST_METHOD") in ("POST", "PUT", "PATCH", "DELETE"):
        return 503, "Sign-in service is not running, so changes are blocked. See stderr.log."
    return None
_acc, _acc_err = _load("access_api")
_map, _map_err = _load("maps_api")
_pub, _pub_err = _load("public_api")          # RSA public data portal (visitors)
_ast, _ast_err = _load("assistant_api")       # "Ask the data" (GPT, free Llama/Qwen fallback)

# Sign-in lives beside the catalogue under the same /portal-api prefix, so the
# frontend's VITE_PORTAL_API base serves both: /portal-api/auth/* and
# /portal-api/signup-requests* go to auth_api.py, everything else to the catalogue.
_cat_wsgi = _bridge(_cat, _cat_err, "catalogue")
_auth_wsgi = _bridge(_auth, _auth_err, "auth", wait_time=60)
AUTH_PREFIXES = ("/portal-api/auth", "/portal-api/signup-requests")


def _catalogue_or_auth(environ, start_response):
    path = environ.get("PATH_INFO", "")
    if path.startswith(AUTH_PREFIXES):
        environ = dict(environ)
        environ["SCRIPT_NAME"] = environ.get("SCRIPT_NAME", "") + "/portal-api"
        environ["PATH_INFO"] = path[len("/portal-api"):]
        return _auth_wsgi(environ, start_response)
    return _cat_wsgi(environ, start_response)


mounts = {
    "/geohub": _bridge(_main, _main_err, "proxy", wait_time=60),
    "/geohub/catalogue": _guard(_catalogue_or_auth, "catalogue"),
    "/geohub/access": _guard(_bridge(_acc, _acc_err, "access"), "access"),
    "/geohub/maps": _guard(_bridge(_map, _map_err, "maps", wait_time=120), "maps"),
    # Public portal: no GeoHub key - visitors have their own accounts (public_api.py)
    "/geohub/public": _bridge(_pub, _pub_err, "public portal"),
    # Public too (both portals call it); assistant_api limits questions per visitor per hour
    "/geohub/assistant": _bridge(_ast, _ast_err, "assistant", wait_time=300),
}

# ---------------------------------------------------------------- routing
from werkzeug.middleware.dispatcher import DispatcherMiddleware  # noqa: E402

application = DispatcherMiddleware(parking_app, mounts)
