#!/usr/bin/env python3
"""
assistant_api.py - "Ask the data": plain-language questions answered from the catalogued tables.

    POST /ask      {q, model: "auto" | "gpt" | "llama", image?: "data:image/...;base64,...",
                    history?: [{q, sql, answer}]}
                   -> {answer, sql, columns, rows, chart, geojson, model, provider, notice, engine, secs}
    GET  /models   the models this server can use (for the model picker)
    GET  /health

How a question is answered
    1. The tables the question is about are picked from the Collate catalogue (names,
       descriptions, columns), so the model reads a short, relevant schema.
    2. The model writes ONE read-only SQL query (and says how to chart / map the result).
       An attached image (map, chart, photo, table screenshot) goes to the model too.
    3. The query is checked (one SELECT, catalogued tables only) and run read-only.
    4. The model turns the rows into a short answer. Rows, a chart and map features come back.

Models - any OpenAI-compatible chat API. Only the ones with settings are used.
    gpt         OPENAI_API_KEY      OPENAI_MODEL        default gpt-4o (reads images too)
    free, tried in the order of ASSISTANT_FREE (default "groq,openrouter,ollama"):
      groq        GROQ_API_KEY        GROQ_MODEL          default llama-3.3-70b-versatile
                                      GROQ_VISION_MODEL   default meta-llama/llama-4-scout-17b-16e-instruct
      openrouter  OPENROUTER_API_KEY  OPENROUTER_MODEL    default meta-llama/llama-3.3-70b-instruct:free
                                      OPENROUTER_VISION_MODEL  (optional)
      ollama      OLLAMA_URL          OLLAMA_MODEL        default qwen2.5-coder:3b  (your own PC / server)
                                      OLLAMA_VISION_MODEL (optional, e.g. qwen2.5vl:3b)
    model "auto" (default) and "gpt": GPT first; if it fails (no credit, bad key, rate limit,
    timeout) the free models answer and the reply says so. "llama": free models only.
    A model that ran out of credit is skipped for ASSISTANT_COOLDOWN seconds (default 900).
    ASSISTANT_GPT_DAILY (default 300) caps GPT calls per day; after that the free models answer.

Data
    PostGIS (PG_HOST, PG_PORT, PG_DB, PG_USER, PG_PASSWORD; read-only role) when reachable and
    PG_ENABLED is not 0. Otherwise the layer files exported for the map
    (MAP_DATA_DIR/<table>.geojson.gz) are loaded into SQLite with computed columns
    _lon, _lat, _length_km, _area_km2 and _geom, so the same questions work on a server
    that cannot reach the database.

Catalogue: OM_URL (…/api/v1), OM_TOKEN, ASSISTANT_SCHEMAS (default OM_SCHEMA / PUBLIC_SCHEMAS /
rsa_gisdb.gisdb.public). Tier1 tables and anything labelled Sensitive, Classified,
Confidential or Restricted are never queried.
Limits: ASSISTANT_RATE_PER_HOUR (default 40 questions per visitor), ASSISTANT_MAX_ROWS (500).

Run locally:  python assistant_api.py          (port 8000, what the portals call by default)
On the live server: mounted at /geohub/assistant by passenger_wsgi.py.
"""
import rwanda_time  # noqa: F401  (first: every time below is Rwanda time)
import gzip
import html
import importlib
import json
import math
import os
import re
import sqlite3
import sys
import threading
import time
from pathlib import Path

import requests
from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware


def _load_env_file():
    path = Path(os.path.expanduser(os.environ.get("GEOHUB_ENV", "~/.geohub.env")))
    if path.exists():
        for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = raw.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                v = v.strip()
                if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
                    v = v[1:-1]
                os.environ.setdefault(k.strip().removeprefix("export ").strip(), v)


# ---------------------------------------------------------------- sections in their own files
# Most of this service lives in assistant_*.py, one file per section. Each is imported where its code
# used to be (so its routes register in the same order), and every name it defines is re-exported here, so
# assistant_api.<name> still works for the modules that use it.
# Started directly (python assistant_api.py) this module is "__main__"; registering it under its own name
# too means the sections, which import from assistant_api, get this same module, not a copy.
sys.modules.setdefault("assistant_api", sys.modules[__name__])
_SECTIONS = []      # section modules imported below, in order


def _wire():
    """Give each section the names it lists in LATE: things defined further down this file or in a
    later section. Called after every section import and once at the end, so a section always sees
    what assistant_api itself would see at that point."""
    g = globals()
    for m in _SECTIONS:
        for n in getattr(m, "LATE", ()):
            if n in g:
                setattr(m, n, g[n])


def _section(name):
    """Import one section here (its routes register now), re-export its names, wire."""
    m = importlib.import_module(name)
    if not hasattr(m, "__all__"):       # the section was imported first and is only half loaded
        raise ImportError(f"import assistant_api before {name}: assistant_api loads the sections")
    _SECTIONS.append(m)
    globals().update({n: getattr(m, n) for n in m.__all__ if hasattr(m, n)})   # some exist only with a flag
    _wire()


_load_env_file()

import om_profile  # noqa: F401  - OM_PROFILE picks Collate / local / public OpenMetadata
OM = os.environ.get("OM_URL", "http://localhost:8585/api/v1").rstrip("/")
OM_TOKEN = os.environ.get("OM_TOKEN", "")
SCHEMAS = [s.strip() for s in (os.environ.get("ASSISTANT_SCHEMAS") or os.environ.get("OM_SCHEMA")
                               or os.environ.get("PUBLIC_SCHEMAS") or "rsa_gisdb.gisdb.public").split(",")
           if s.strip()]
DATA = Path(os.path.expanduser(os.environ.get("MAP_DATA_DIR", "~/geohub_data/layers")))
MAX_ROWS = int(os.environ.get("ASSISTANT_MAX_ROWS", "500"))
MAX_FEATURES = int(os.environ.get("ASSISTANT_MAX_FEATURES", "3000"))
RATE = int(os.environ.get("ASSISTANT_RATE_PER_HOUR", "40"))
GPT_DAILY = int(os.environ.get("ASSISTANT_GPT_DAILY", "300"))
COOLDOWN = int(os.environ.get("ASSISTANT_COOLDOWN", "900"))
PORT = int(os.environ.get("ASSISTANT_PORT", "8000"))

app = FastAPI(title="GeoHub Assistant", version="2.0.0",
              description="Plain-language questions over the catalogued tables: GPT with free "
                          "Llama/Qwen fallback, read-only SQL, charts, tables and map features.")
app.add_middleware(CORSMiddleware,
                   allow_origins=[o.strip() for o in os.environ.get("CORS_ORIGINS", "*").split(",") if o.strip()],
                   allow_methods=["GET", "POST", "DELETE", "OPTIONS"], allow_headers=["*"])

_section("assistant_models")


_section("assistant_catalogue")


_section("assistant_engines")


_section("assistant_answers")


_section("assistant_history")


_section("assistant_routes")


_section("assistant_ask")


_wire()   # every section now sees the final names (see _wire)
from assistant_models import _providers  # noqa: E402  (used below)
from assistant_catalogue import engine  # noqa: E402
from assistant_history import HISTORY_DB, _hist_conn  # noqa: E402


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "init-db":       # python assistant_api.py init-db
        if not HISTORY_DB:
            raise SystemExit("Set ASSISTANT_DB_URL or PUBLIC_DB_URL (in ~/.geohub.env) first.")
        conn = _hist_conn()
        if "--grant" in sys.argv:                            # e.g. init-db --grant wheercwd (phpPgAdmin's user)
            role = sys.argv[sys.argv.index("--grant") + 1]
            if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", role):
                raise SystemExit("--grant needs a database user name")
            cur = conn.cursor()
            cur.execute(f'GRANT SELECT, INSERT, UPDATE, DELETE ON assistant_chats TO "{role}"')
            cur.execute(f'GRANT USAGE, SELECT ON SEQUENCE assistant_chats_id_seq TO "{role}"')
            cur.close()
            print(f"{role} can now read and manage assistant_chats (e.g. in phpPgAdmin).")
        conn.close()
        print("Table assistant_chats is ready.")
        raise SystemExit(0)
    import uvicorn
    # On your PC the portal's map layers also came from port 8000 (the old geohub_api.py), so they
    # are served here too, from maps_api.py. Not online: there /geohub/maps (with the key) serves them.
    try:
        import maps_api as _maps
        app.router.routes.extend(r for r in _maps.app.router.routes if getattr(r, "path", "").startswith("/layers"))
    except Exception as _e:                              # noqa: BLE001 - layers are optional here
        print(f"[assistant] map layers not served here ({type(_e).__name__}: {_e})")
    gpt, free = _providers()
    print(f"GeoHub assistant on http://localhost:{PORT}   engine: {engine()}   "
          f"GPT: {'yes' if gpt else 'no'}   free: {', '.join(p['label'] for p in free) or 'none'}")
    uvicorn.run(app, host="0.0.0.0", port=PORT, log_level="warning")
