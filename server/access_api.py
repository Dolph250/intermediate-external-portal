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
import importlib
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


# ---------------------------------------------------------------- sections in their own files
# Most of this service lives in access_*.py, one file per section. Each is imported where its code
# used to be (so its routes register in the same order), and every name it defines is re-exported here, so
# access_api.<name> still works for the modules that use it.
# Started directly (python access_api.py) this module is "__main__"; registering it under its own name
# too means the sections, which import from access_api, get this same module, not a copy.
sys.modules.setdefault("access_api", sys.modules[__name__])
_SECTIONS = []      # section modules imported below, in order


def _wire():
    """Give each section the names it lists in LATE: things defined further down this file or in a
    later section. Called after every section import and once at the end, so a section always sees
    what access_api itself would see at that point."""
    g = globals()
    for m in _SECTIONS:
        for n in getattr(m, "LATE", ()):
            if n in g:
                setattr(m, n, g[n])


def _section(name):
    """Import one section here (its routes register now), re-export its names, wire."""
    m = importlib.import_module(name)
    if not hasattr(m, "__all__"):       # the section was imported first and is only half loaded
        raise ImportError(f"import access_api before {name}: access_api loads the sections")
    _SECTIONS.append(m)
    globals().update({n: getattr(m, n) for n in m.__all__ if hasattr(m, n)})   # some exist only with a flag
    _wire()

_section("access_pg")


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

_section("access_store")
from access_store import store_label  # noqa: E402  (used below)


_section("access_catalogue")


_section("access_requests")


_section("access_read")


_section("access_geometry")


_section("access_downloads")


_section("access_packages")


_wire()   # every section now sees the final names (see _wire)


if __name__ == "__main__":
    if not OM_TOKEN:
        raise SystemExit("OM_TOKEN is not set.")
    import uvicorn
    print(f"data access on http://localhost:{PORT}   requests stored in: {store_label()}")
    print(mailer.check() if mailer else "email: mailer.py missing")
    if mailer:
        print("new-request alerts go to:", ", ".join(mailer.admin_emails()) or "(nobody: set GEOHUB_TEAM)")
    uvicorn.run(app, host="0.0.0.0", port=PORT, log_level="warning")
