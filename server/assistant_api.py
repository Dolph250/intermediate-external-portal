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
import json
import math
import os
import re
import sqlite3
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


# =================================================================== models
def _providers():
    """Every configured model, GPT first. Read at call time so ~/.geohub.env edits apply on restart."""
    e = os.environ.get
    out = {}
    if e("OPENAI_API_KEY"):
        out["openai"] = {"id": "openai", "kind": "gpt", "label": f"GPT ({e('OPENAI_MODEL', 'gpt-4o')})",
                         "base": e("OPENAI_BASE_URL", "https://api.openai.com/v1"), "key": e("OPENAI_API_KEY"),
                         "model": e("OPENAI_MODEL", "gpt-4o"), "vision": e("OPENAI_VISION_MODEL", e("OPENAI_MODEL", "gpt-4o")),
                         "timeout": 60}
    if e("GROQ_API_KEY"):
        m = e("GROQ_MODEL", "llama-3.3-70b-versatile")
        out["groq"] = {"id": "groq", "kind": "free", "label": f"Llama ({m}, Groq)",
                       "base": "https://api.groq.com/openai/v1", "key": e("GROQ_API_KEY"), "model": m,
                       "vision": e("GROQ_VISION_MODEL", "meta-llama/llama-4-scout-17b-16e-instruct"), "timeout": 60}
    if e("OPENROUTER_API_KEY"):
        m = e("OPENROUTER_MODEL", "meta-llama/llama-3.3-70b-instruct:free")
        out["openrouter"] = {"id": "openrouter", "kind": "free", "label": f"{m.split('/')[-1]} (OpenRouter)",
                             "base": "https://openrouter.ai/api/v1", "key": e("OPENROUTER_API_KEY"), "model": m,
                             "vision": e("OPENROUTER_VISION_MODEL", ""), "timeout": 90}
    if e("OLLAMA_URL"):
        m = e("OLLAMA_MODEL", "qwen2.5-coder:3b")
        out["ollama"] = {"id": "ollama", "kind": "free", "label": f"{m} (Ollama)",
                         "base": e("OLLAMA_URL").rstrip("/") + "/v1", "key": "ollama", "model": m,
                         "vision": e("OLLAMA_VISION_MODEL", ""), "timeout": int(e("OLLAMA_TIMEOUT", "240"))}
    order = [x.strip() for x in e("ASSISTANT_FREE", "groq,openrouter,ollama").split(",") if x.strip()]
    free = [out[k] for k in order if k in out] + [p for k, p in out.items() if p["kind"] == "free" and k not in order]
    return out.get("openai"), free


_down = {}              # provider id -> (until, why)
_gpt_day = {"day": None, "n": 0}
_state_lock = threading.Lock()


class LLMError(Exception):
    def __init__(self, provider, message, credit=False):
        super().__init__(message)
        self.provider, self.credit = provider, credit


def _chain(choice, needs_vision):
    gpt, free = _providers()
    chain = []
    if choice in ("auto", "gpt") and gpt:
        with _state_lock:
            today = time.strftime("%Y-%m-%d")
            if _gpt_day["day"] != today:
                _gpt_day.update(day=today, n=0)
            over = _gpt_day["n"] >= GPT_DAILY
        if not over:
            chain.append(gpt)
    chain += free
    now = time.time()
    live = [p for p in chain if _down.get(p["id"], (0,))[0] < now]
    chain = live or chain                       # everything cooling down: try anyway
    if needs_vision:                            # models that can read the image first
        chain = [p for p in chain if p.get("vision")] + [p for p in chain if not p.get("vision")]
    return chain


def _chat(p, messages, json_mode=True, image=False):
    """One OpenAI-compatible chat call. Raises LLMError with credit=True for quota / key problems."""
    body = {"model": p["vision"] if image and p.get("vision") else p["model"],
            "messages": messages, "temperature": 0}
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    headers = {"Authorization": f"Bearer {p['key']}", "Content-Type": "application/json"}
    if p["id"] == "openrouter":
        headers.update({"HTTP-Referer": os.environ.get("PUBLIC_PORTAL_URL", "https://dolph250.github.io"),
                        "X-Title": "RSA GeoHub assistant"})
    try:
        r = requests.post(f"{p['base']}/chat/completions", json=body, headers=headers, timeout=p["timeout"])
    except requests.RequestException as e:
        raise LLMError(p, f"{p['label']} did not answer ({type(e).__name__})")
    if r.status_code == 400 and json_mode and "response_format" in r.text:
        return _chat(p, messages, json_mode=False, image=image)
    if r.status_code >= 400:
        text = r.text[:300]
        credit = r.status_code in (401, 402, 403) or "insufficient_quota" in text or "billing" in text.lower() \
            or (r.status_code == 429 and ("quota" in text.lower() or "credit" in text.lower()))
        raise LLMError(p, f"{p['label']}: HTTP {r.status_code} {text}", credit=credit)
    try:
        return r.json()["choices"][0]["message"]["content"] or ""
    except (ValueError, KeyError, IndexError):
        raise LLMError(p, f"{p['label']} sent an answer that could not be read")


def _ask_models(chain, messages, json_mode=True, image=False):
    """Try each model in turn. Returns (text, provider, notes about the ones that failed)."""
    notes = []
    for p in chain:
        if p["kind"] == "gpt":
            with _state_lock:
                _gpt_day["n"] += 1
        try:
            msgs = messages if (not image or p.get("vision")) else _strip_images(messages)
            text = _chat(p, msgs, json_mode, image=image and bool(p.get("vision")))
            return text, p, notes
        except LLMError as e:
            why = "ran out of credit or the key was refused" if e.credit else "was not available"
            notes.append(f"{p['label']} {why}")
            print(f"[assistant] {e}")
            with _state_lock:
                _down[p["id"]] = (time.time() + (COOLDOWN if e.credit else 60), str(e))
    raise HTTPException(503, "No language model is available right now. " + "; ".join(notes or [
        "Set OPENAI_API_KEY, or a free model (GROQ_API_KEY, OPENROUTER_API_KEY or OLLAMA_URL), in ~/.geohub.env."]))


def _strip_images(messages):
    out = []
    for m in messages:
        if isinstance(m.get("content"), list):
            text = " ".join(c.get("text", "") for c in m["content"] if c.get("type") == "text")
            out.append({**m, "content": text + "\n(An image was attached, but this model cannot read images.)"})
        else:
            out.append(m)
    return out


def _json(text):
    text = (text or "").strip()
    m = re.search(r"\{.*\}", text, re.S)
    try:
        return json.loads(m.group(0) if m else text)
    except ValueError:
        sql = re.search(r"```(?:sql)?\s*(.*?)```", text, re.S | re.I)
        return {"sql": sql.group(1).strip()} if sql else {"answer": text}


# =================================================================== catalogue
_cat = {"at": 0, "tables": []}
_cat_lock = threading.Lock()


def _plain(text, limit=None):
    t = html.unescape(re.sub(r"<[^>]+>", " ", text or ""))
    t = re.sub(r"\*\*|__", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t[:limit].rstrip() + "…" if limit and len(t) > limit else t


_HIDDEN = {t.strip().lower() for t in os.environ.get(
    "PUBLIC_HIDDEN_LABELS", "Sensitive,Classified,Confidential,Restricted,Internal").split(",") if t.strip()}


# "Internal" data may be answered about inside GeoHub (signed-in staff), never on the public portal.
_INTERNAL = {"internal"}


def _hidden_tag(fqn):
    """Sensitive / Classified / Confidential / Restricted (any classification): never answered about."""
    return bool(fqn) and fqn.rsplit(".", 1)[-1].lower() in (_HIDDEN - _INTERNAL)


def _internal_tag(fqn):
    return bool(fqn) and fqn.rsplit(".", 1)[-1].lower() in (_HIDDEN & _INTERNAL)


def catalogue():
    """Catalogued tables the assistant may query: name, title, description, columns."""
    with _cat_lock:
        if time.time() - _cat["at"] < 600 and _cat["tables"]:
            return _cat["tables"]
    out = []
    for schema in SCHEMAS:
        after = None
        while True:
            params = {"databaseSchema": schema, "limit": 100, "fields": "columns,tags,extension"}
            if after:
                params["after"] = after
            try:
                r = requests.get(f"{OM}/tables", params=params, timeout=40,
                                 headers={"Authorization": f"Bearer {OM_TOKEN}"})
                r.raise_for_status()
                page = r.json()
            except requests.RequestException as e:
                print(f"[assistant] catalogue {schema}: {e}")
                break
            for t in page.get("data", []):
                tags = [g.get("tagFQN", "") for g in t.get("tags") or []]
                if any(x.startswith("Tier.Tier1") or _hidden_tag(x) for x in tags):
                    continue
                ready = (t.get("extension") or {}).get(os.environ.get("READY_PROPERTY", "isReady"))
                ready = ready[0] if isinstance(ready, list) and ready else ready
                if ready is False or str(ready).strip().lower() in {"no", "false", "0", "n", "not ready", "draft"}:
                    continue                         # isReady = No: not published, not answered about
                # columns tagged Sensitive (PII.Sensitive, ...) are not shown to the model nor returned
                hidden = {c["name"] for c in t.get("columns") or []
                          if any(_hidden_tag(g.get("tagFQN") or "") for g in c.get("tags") or [])}
                internal_cols = {c["name"] for c in t.get("columns") or []
                                 if any(_internal_tag(g.get("tagFQN") or "") for g in c.get("tags") or [])}
                cols = [{"name": c["name"], "type": (c.get("dataTypeDisplay") or c.get("dataType") or "").lower(),
                         "desc": _plain(c.get("description"), 110)} for c in t.get("columns") or []
                        if c["name"] not in hidden]
                out.append({"name": t["name"], "title": t.get("displayName") or t["name"],
                            "schema": t["fullyQualifiedName"].split(".")[-2],
                            "desc": _plain(t.get("description"), 260), "columns": cols, "hidden": hidden,
                            "internal": any(_internal_tag(x) for x in tags), "internalCols": internal_cols})
            after = (page.get("paging") or {}).get("after")
            if not after:
                break
    with _cat_lock:
        if out or not _cat["tables"]:
            _cat.update(at=time.time(), tables=out)
        return _cat["tables"]


SYNONYMS = {
    "tower": "towers telecom antenna mast operator", "operator": "towers telecom",
    "mv": "medium voltage power_mv", "lv": "low voltage power_lv", "power": "electricity voltage line",
    "electricity": "power voltage", "fibre": "fiber optic cable", "fiber": "fibre optic cable",
    "bus": "bus_stops bus_info stop transport", "school": "schools education", "schools": "education",
    "health": "hospital clinic facility health_rw", "hospital": "health", "clinic": "health",
    "water": "water_rw water point source", "sector": "sectors boundaries", "district": "sectors district",
    "village": "village boundaries", "parcel": "parcels kgl_parcels land", "building": "houses footprints",
    "house": "houses buildings footprints", "zoning": "masterplan",
}
GEOM_TYPES = ("geometry", "geography", "point", "linestring", "polygon", "multi")


def _route(question, tables, k):
    words = set(re.findall(r"[a-z0-9_]+", question.lower()))
    for w in list(words):
        words |= set(SYNONYMS.get(w, "").split())

    def score(t):
        hay = " ".join([t["name"].replace("_", " "), t["name"], t["title"].lower(), t["desc"].lower(),
                        " ".join(c["name"] for c in t["columns"])])
        s = sum(3 for w in words if len(w) > 1 and w in t["name"].lower())
        s += sum(1 for w in words if len(w) > 2 and w in hay)
        return s
    ranked = sorted(tables, key=score, reverse=True)
    picked = [t for t in ranked[:k] if score(t) > 0]
    return picked or ranked[:min(k, 3)]


def _file_columns(name):
    """The columns the server's copy of a layer really has ({lower name: (name, type)}), or None."""
    try:
        conn = _sqlite_for([name])
        with _sq_lock:
            info = conn.execute(f'PRAGMA table_info("{name}")').fetchall()
    except Exception:                                   # noqa: BLE001
        return None
    return {r[1].lower(): (r[1], (r[2] or "text").lower()) for r in info if not r[1].startswith("_")} or None


def _schema_text(tables, engine):
    lines = []
    for t in tables:
        cols = t["columns"]
        if engine == "files":
            # The exported file can differ from the catalogue (columns renamed or left out): describe
            # only what the SQLite copy really has, so the model never writes a column that is not there.
            real = _file_columns(t["name"])
            if real is None:
                lines.append(f'TABLE {t["name"]}  -- {t["title"]}: NO DATA ON THIS SERVER, do not query it')
                continue
            hidden = {h.lower() for h in t.get("hidden") or ()}
            known = {c["name"].lower(): c for c in cols}
            cols = [{"name": n, "type": known.get(k, {}).get("type") or typ, "desc": known.get(k, {}).get("desc", "")}
                    for k, (n, typ) in real.items() if k not in hidden]
        lines.append(f'TABLE {t["name"]}  -- {t["title"]}: {t["desc"]}')
        for c in cols:
            typ = "geometry" if any(g in c["type"] for g in GEOM_TYPES) else c["type"]
            if engine == "files" and typ in ("text", "") and (_DATE_NAME.search(c["name"]) and
                                                         any(w in (c.get("type") or "").lower() for w in ("date", "time", "text"))):
                typ = "text (date 'YYYY-MM-DD HH:MM:SS' when it holds dates)"
            lines.append(f'  {c["name"]} {typ}' + (f'  -- {c["desc"]}' if c["desc"] else ""))
        if engine == "files":
            lines.append("  _lon real, _lat real  -- centre of the feature (WGS 84)")
            lines.append("  _length_km real  -- length of a line feature in km (0 for points)")
            lines.append("  _area_km2 real  -- area of a polygon feature in km2 (0 otherwise)")
            lines.append("  _geom text  -- the feature's GeoJSON geometry (select it AS geojson for a map)")
    return "\n".join(lines)


# =================================================================== data engines
def _pg_cfg():
    return {"host": os.environ.get("PG_HOST", "127.0.0.1"), "port": int((os.environ.get("PG_PORT") or "5434").strip()),
            "dbname": os.environ.get("PG_DB", "gisdb"), "user": os.environ.get("PG_USER", "chatbot_ro"),
            "password": os.environ.get("PG_PASSWORD") or os.environ.get("PGPASSWORD", "")}


_engine = {"at": 0, "name": None}


def engine():
    """'postgis' when the database answers, else 'files' (exported layers in SQLite)."""
    if time.time() - _engine["at"] < 300 and _engine["name"]:
        return _engine["name"]
    name = "files"
    cfg = _pg_cfg()
    if os.environ.get("PG_ENABLED", "1") != "0" and cfg["password"]:
        try:
            import pgdb
            pgdb.connect(cfg, readonly=True, timeout=5).close()
            name = "postgis"
        except Exception as e:                       # noqa: BLE001
            print(f"[assistant] PostGIS not reachable ({type(e).__name__}); using the exported layer files")
    _engine.update(at=time.time(), name=name)
    return name


def _run_postgis(sql, limit=MAX_ROWS):
    import pgdb
    conn = pgdb.connect(_pg_cfg(), readonly=True, timeout=10)
    try:
        cur = conn.cursor()
        cur.execute("SET statement_timeout = 25000")
        total = None
        cur.execute(f"SELECT * FROM ({sql}) AS answer LIMIT {int(limit)}")
        cols = [d[0] for d in cur.description]
        rows = cur.fetchall()
        if len(rows) >= limit:                            # how many there are in all
            cur.execute(f"SELECT count(*) FROM ({sql}) AS answer")
            total = cur.fetchone()[0]
        cur.close()
        return cols, [list(r) for r in rows], total if total is not None else len(rows)
    finally:
        conn.close()


# --- exported layer files -> SQLite -----------------------------------------
_sq = {"conn": None, "tables": {}, "broken": {}}
_sq_lock = threading.Lock()
R_EARTH = 6371.0088


def _coords(g):
    if not g:
        return []
    t, c = g.get("type"), g.get("coordinates")
    if t == "Point":
        return [c]
    if t in ("MultiPoint", "LineString"):
        return c
    if t in ("MultiLineString", "Polygon"):
        return [p for part in c for p in part]
    if t == "MultiPolygon":
        return [p for poly in c for ring in poly for p in ring]
    if t == "GeometryCollection":
        return [p for gg in g.get("geometries", []) for p in _coords(gg)]
    return []


def _hav(a, b):
    lon1, lat1, lon2, lat2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * R_EARTH * math.asin(min(1, math.sqrt(h)))


def _length_km(g):
    t, c = (g or {}).get("type"), (g or {}).get("coordinates")
    lines = [c] if t == "LineString" else c if t == "MultiLineString" else []
    return sum(_hav(line[i], line[i + 1]) for line in lines for i in range(len(line) - 1))


def _ring_area(ring):
    if len(ring) < 3:
        return 0.0
    lat0 = math.radians(sum(p[1] for p in ring) / len(ring))
    kx, ky = math.cos(lat0) * math.pi * R_EARTH / 180, math.pi * R_EARTH / 180
    s = sum((ring[i][0] * kx) * (ring[i + 1][1] * ky) - (ring[i + 1][0] * kx) * (ring[i][1] * ky)
            for i in range(len(ring) - 1))
    return abs(s) / 2


def _area_km2(g):
    t, c = (g or {}).get("type"), (g or {}).get("coordinates")
    polys = [c] if t == "Polygon" else c if t == "MultiPolygon" else []
    return sum(max(0.0, _ring_area(p[0]) - sum(_ring_area(h) for h in p[1:])) for p in polys if p)


def _sqlite_type(values):
    vals = [v for v in values if v is not None and v != ""]
    if vals and all(isinstance(v, bool) or isinstance(v, int) for v in vals):
        return "INTEGER"
    if vals and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in vals):
        return "REAL"
    return "TEXT"


_DATE_NAME = re.compile(r"(date|time|_dt$|^dt_|created|edited|updated|acq_|day$|timestamp)", re.I)


def _date_columns(cols, feats):
    """Columns holding dates as epoch milliseconds (how ArcGIS exports date fields): their name looks like
    a date and their numbers fall between 1970 and 2100."""
    out = set()
    for c in cols:
        if not _DATE_NAME.search(c):
            continue
        vals = [(f.get("properties") or {}).get(c) for f in feats[:2000]]
        nums = [v for v in vals if isinstance(v, (int, float)) and not isinstance(v, bool)]
        if nums and len(nums) >= 0.8 * len([v for v in vals if v not in (None, "")]) and \
                all(0 <= v <= 4102444800000 for v in nums) and max(nums) > 1e11:
            out.add(c)
    return out


def _iso(v):
    """Epoch milliseconds -> 'YYYY-MM-DD HH:MM:SS' (UTC); anything else unchanged."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        try:
            return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(v / 1000))
        except (OverflowError, OSError, ValueError):
            return None
    return v


def _sqlite_for(names):
    """An in-memory SQLite database holding the exported layers of these tables (cached)."""
    with _sq_lock:
        if _sq["conn"] is None:
            _sq["conn"] = sqlite3.connect(":memory:", check_same_thread=False)
        conn = _sq["conn"]
        for name in names:
            path = DATA / f"{name}.geojson.gz"
            if not path.exists():
                continue
            mtime = path.stat().st_mtime
            if _sq["tables"].get(name) == mtime:
                continue
            try:
                with gzip.open(path, "rt", encoding="utf-8") as fh:
                    text = fh.read()
                try:
                    feats = json.loads(text).get("features", [])
                except ValueError:
                    # exporters sometimes write nan / None; Python's JSON reader wants NaN / null
                    feats = json.loads(re.sub(r"(?<=[:\[,])\s*(nan|None|undefined)\s*(?=[,\]}])", " null", text)).get("features", [])
            except (OSError, ValueError, EOFError) as e:
                _sq["broken"][name] = (mtime, f"{type(e).__name__}: {e}")
                print(f"[assistant] layer file {path} cannot be read ({e}); re-export it with export_layers.py")
                continue
            _sq["broken"].pop(name, None)
            cols = []
            for f in feats[:500]:
                cols += [k for k in (f.get("properties") or {}) if k not in cols and not k.startswith("_")]
            dates = _date_columns(cols, feats)
            types = {c: ("TEXT" if c in dates else _sqlite_type([(f.get("properties") or {}).get(c) for f in feats[:2000]]))
                     for c in cols}
            conn.execute(f'DROP TABLE IF EXISTS "{name}"')
            conn.execute(f'CREATE TABLE "{name}" (' + ", ".join(
                [f'"{c}" {types[c]}' for c in cols] +
                ['"_lon" REAL', '"_lat" REAL', '"_length_km" REAL', '"_area_km2" REAL', '"_geom" TEXT']) + ")")
            rows = []
            for f in feats:
                p, g = f.get("properties") or {}, f.get("geometry")
                pts = _coords(g)
                lon = sum(x[0] for x in pts) / len(pts) if pts else None
                lat = sum(x[1] for x in pts) / len(pts) if pts else None
                vals = [_iso(p.get(c)) if c in dates else
                        (p.get(c) if not isinstance(p.get(c), (dict, list)) else json.dumps(p.get(c))) for c in cols]
                rows.append(vals + [lon, lat, round(_length_km(g), 4), round(_area_km2(g), 6),
                                    json.dumps(g) if g else None])
            conn.executemany(f'INSERT INTO "{name}" VALUES ({", ".join("?" * (len(cols) + 5))})', rows)
            conn.commit()
            _sq["tables"][name] = mtime
            print(f"[assistant] loaded {name}: {len(rows)} features")
        return conn


def broken_layers():
    """Exported layer files that could not be read (still the same file on disk)."""
    out = {}
    for name, (mtime, why) in list(_sq["broken"].items()):
        p = DATA / f"{name}.geojson.gz"
        if p.exists() and p.stat().st_mtime == mtime:
            out[name] = why
    return out


def _run_sqlite(sql, names, limit=MAX_ROWS):
    conn = _sqlite_for(names)
    bad = [n for n in names if n in broken_layers()]
    if bad:
        raise ValueError(f"the exported layer file of {', '.join(bad)} on this server is damaged and cannot be read "
                         f"- use another table, or ask an admin to re-export it")
    with _sq_lock:
        started = time.time()
        conn.set_progress_handler(lambda: 1 if time.time() - started > 20 else 0, 20000)
        try:
            cur = conn.execute(f"SELECT * FROM ({sql}) AS answer LIMIT {int(limit)}")
            cols = [d[0] for d in cur.description]
            rows = [list(r) for r in cur.fetchall()]
            if len(rows) >= limit:
                return cols, rows, conn.execute(f"SELECT count(*) FROM ({sql}) AS answer").fetchone()[0]
            return cols, rows, len(rows)
        finally:
            conn.set_progress_handler(None, 0)


# =================================================================== SQL safety
FORBIDDEN = re.compile(
    r"\b(insert|update|delete|merge|drop|alter|create|truncate|grant|revoke|copy|vacuum|analyze|attach|"
    r"detach|pragma|call|execute|do|lock|listen|notify|set|reset|load|import|pg_\w+|lo_\w+|dblink\w*|"
    r"information_schema|sqlite_\w+)\b", re.I)


def check_sql(sql, allowed):
    s = (sql or "").strip().rstrip(";").strip()
    s = re.sub(r"^```(?:sql)?|```$", "", s, flags=re.I).strip()
    if not re.match(r"(?is)^(select|with)\b", s):
        raise ValueError("Only SELECT queries are allowed.")
    bare = re.sub(r"'(?:[^']|'')*'", "''", s)              # ignore text inside string literals
    if ";" in bare:
        raise ValueError("Only one statement is allowed.")
    bad = FORBIDDEN.search(re.sub(r'"[^"]*"', '""', bare))
    if bad:
        raise ValueError(f"'{bad.group(0)}' is not allowed in a question query.")
    ctes = {m.lower() for m in re.findall(r"(?i)(?:with|,)\s*([a-z_][\w]*)\s+as\s*\(", bare)}
    for ref in re.findall(r'(?i)\b(?:from|join)\s+((?:"?[\w]+"?\.)?"?[\w]+"?)', bare):
        name = ref.replace('"', "").split(".")[-1].lower()
        if name not in allowed and name not in ctes:
            raise ValueError(f"Table {name} is not in the catalogue the assistant can read.")
    return s


# =================================================================== answers
def _cell(v):
    if v is None or isinstance(v, (bool, int, str)):
        return v
    if isinstance(v, float):
        return None if math.isnan(v) or math.isinf(v) else round(v, 6)
    try:
        import decimal
        if isinstance(v, decimal.Decimal):
            return float(v)
    except ImportError:
        pass
    if isinstance(v, (bytes, memoryview)):
        return None
    return str(v)


def _num(v):
    try:
        return float(v) if v is not None and v != "" and not isinstance(v, bool) else None
    except (TypeError, ValueError):
        return None


def _chart(spec, cols, rows):
    """The model's chart hint -> {kind, labels, series:[{name, values}], ylabel} (MiniChart format)."""
    if not rows or len(cols) < 2:
        return None
    spec = spec if isinstance(spec, dict) else {}
    kind = (spec.get("kind") or "").lower()
    if kind == "none":
        return None
    x = spec.get("x") if spec.get("x") in cols else None
    ys = [y for y in (spec.get("y") if isinstance(spec.get("y"), list) else [spec.get("y")]) if y in cols and y != x]
    if not x or not ys:                                  # guess: first text column, numeric columns
        numeric = [c for i, c in enumerate(cols) if all(_num(r[i]) is not None for r in rows[:50] if r[i] is not None)
                   and any(r[i] is not None for r in rows[:50])]
        x = x or next((c for c in cols if c not in numeric), None)
        ys = ys or [c for c in numeric if c != x][:3]
        if not x or not ys or not 2 <= len(rows) <= 60:
            return None
        kind = kind or "bar"
    if kind not in ("bar", "line", "pie"):
        kind = "line" if re.search(r"year|date|month|day|time", x, re.I) else "bar"
    xi = cols.index(x)
    if kind == "pie":                                   # every group counts: top 7 + "Other"
        yi = cols.index(ys[0])
        ranked = sorted(rows, key=lambda r: _num(r[yi]) or 0, reverse=True)
        labels = [str(r[xi]) for r in ranked[:7]]
        values = [_num(r[yi]) for r in ranked[:7]]
        rest = sum(_num(r[yi]) or 0 for r in ranked[7:])
        if len(ranked) > 7:
            labels.append(f"Other ({len(ranked) - 7})")
            values.append(rest)
        return {"kind": "pie", "labels": labels, "series": [{"name": ys[0], "values": values}],
                "ylabel": spec.get("ylabel") or ys[0], "title": spec.get("title") or ""}
    data = rows[:60 if kind != "line" else 400]
    series = [{"name": y, "values": [_num(r[cols.index(y)]) for r in data]} for y in ys[:4]]
    if not any(v is not None for s in series for v in s["values"]):
        return None
    return {"kind": kind, "labels": [str(r[xi]) for r in data], "series": series,
            "ylabel": spec.get("ylabel") or (ys[0] if len(ys) == 1 else ""),
            "title": spec.get("title") or ""}


def _features(cols, rows):
    if "geojson" not in cols:
        return cols, rows, None
    gi = cols.index("geojson")
    keep = [i for i in range(len(cols)) if i != gi]
    feats = []
    for r in rows[:MAX_FEATURES]:
        try:
            g = json.loads(r[gi]) if isinstance(r[gi], str) else r[gi]
        except ValueError:
            g = None
        if g:
            feats.append({"type": "Feature", "geometry": g, "properties": {cols[i]: r[i] for i in keep}})
    return [cols[i] for i in keep], [[r[i] for i in keep] for r in rows], (
        {"type": "FeatureCollection", "features": feats} if feats else None)


SYSTEM = """You are the data assistant of the Rwanda Space Agency GeoHub. You answer questions about Rwanda's
infrastructure datasets by writing ONE read-only SQL query over the tables below.

Reply with JSON only:
{{"sql": "<one SELECT query, or null>",
  "answer": "<only when no query is needed: greeting, help, describing an attached image, or a question the tables cannot answer>",
  "chart": {{"kind": "bar|line|pie|none", "x": "<label column>", "y": ["<numeric column>"], "ylabel": "<unit>"}},
  "title": "<short title for the result>"}}

SQL rules ({dialect}):
- Use only these tables and columns. Double-quote identifiers that are not lower-case.
- Prefer aggregates (COUNT, SUM, AVG) with GROUP BY and ORDER BY for "how many / per / total" questions.
- NEVER put LIMIT on a grouped or aggregate query: return every group (Rwanda has 5 provinces, 30 districts,
  416 sectors), even when a chart is asked for. Only lists of individual features get LIMIT 200.
- Group place names robustly: GROUP BY TRIM(column) and skip NULL / empty names unless the user asks for them.
- Place names: compare case-insensitively ({like}) on the province / district / sector / cell / village columns.
- When listing features, return at most 200 rows and the most useful columns, not every column.
{geo}
- Charts: bar for categories, line for years or dates, pie for shares of a whole (small groups are merged
  into "Other" automatically, so still return all groups).
- Dates and time series: today is {today}. The tables hold the data for every date they cover, including
  recent months: NEVER answer that a period is outside your knowledge or training; write the query.
  {dates}
  For "from June 2026 to July 2026" filter the whole months (date >= '2026-06-01' AND date < '2026-08-01').
  For "over time / per month / trend / as a chart" group by the period, order by it, and use a line chart
  with the period as x (several series: one y column each). Return the rows even when only a few periods have data.

Tables:
{schema}

Other catalogued tables (ask about them by name): {others}"""

GEO = {
    "postgis": "- PostGIS: lengths in km = SUM(ST_Length(geom::geography))/1000; areas in km2 = ST_Area(geom::geography)/1e6; "
               "distances in m = ST_Distance(a.geom::geography, b.geom::geography).\n"
               "- To show features on a map (\"show / where / map\"), also select ST_AsGeoJSON(<geometry column>) AS geojson, "
               "together with 1-3 columns that describe each feature (name, district, type) - never only the geometry.",
    "files": "- SQLite: no spatial functions. Use _length_km for lengths, _area_km2 for areas, _lon/_lat for positions.\n"
             "- To show features on a map (\"show / where / map\"), also select _geom AS geojson, "
               "together with 1-3 columns that describe each feature (name, district, type) - never only the geometry.",
}


def _messages(question, image, history, tables, others, eng):
    sys_prompt = SYSTEM.format(
        dialect="PostgreSQL with PostGIS" if eng == "postgis" else "SQLite",
        like="ILIKE '%name%'" if eng == "postgis" else "LOWER(col) LIKE '%name%'",
        geo=GEO[eng], schema=_schema_text(tables, eng), others=", ".join(others) or "-",
        today=time.strftime("%Y-%m-%d"),
        dates=("Date columns are text 'YYYY-MM-DD HH:MM:SS' (UTC): month = substr(col, 1, 7), year = substr(col, 1, 4), "
               "day = substr(col, 1, 10); compare with ISO strings." if eng == "files" else
               "Date columns are timestamps: month = to_char(col, 'YYYY-MM'), year = extract(year from col); "
               "compare with DATE 'YYYY-MM-DD'."))
    msgs = [{"role": "system", "content": sys_prompt}]
    for h in (history or [])[-4:]:
        if h.get("q"):
            msgs.append({"role": "user", "content": str(h["q"])[:500]})
            msgs.append({"role": "assistant", "content": json.dumps(
                {"sql": h.get("sql"), "answer": str(h.get("answer") or "")[:400]})})
    if image:
        msgs.append({"role": "user", "content": [{"type": "text", "text": question or "What does this image show?"},
                                                 {"type": "image_url", "image_url": {"url": image}}]})
    else:
        msgs.append({"role": "user", "content": question})
    return msgs


def _summary_messages(question, cols, rows, title, total=None):
    sample = [dict(zip(cols, r)) for r in rows[:60]]
    totals = {c: round(sum(_num(r[i]) or 0 for r in rows), 3) for i, c in enumerate(cols)
              if rows and all(_num(r[i]) is not None for r in rows if r[i] is not None)
              and any(_num(r[i]) is not None for r in rows) and not re.search(r"id$|year|lat|lon", c, re.I)}
    return [{"role": "system", "content":
             "Answer the user's question from the query result in 1-3 short sentences of plain language. "
             "Use ONLY numbers that appear in the result or the totals given; never estimate. Say how many groups "
             "or rows there are and the total when it is a count or sum, then name the top items (and the lowest "
             "when comparing). Units where known. Do not describe or suggest charts, never mention SQL. "
             "If the result is empty, say that nothing matched and suggest a way to rephrase."},
            {"role": "user", "content": f"Question: {question}\nResult: {len(rows)} rows ("
                                        f"{'complete' if not total or total <= len(rows) else f'the first {len(rows)} of {total} matching; say so'}"
                                        f"{', first 60 shown' if len(rows) > 60 else ''}), columns {cols}"
                                        f"{', title ' + title if title else ''}; column totals {totals}:\n"
                                        f"{json.dumps(sample, default=str)[:7000]}"}]


# =================================================================== chat history (hosted PostgreSQL)
# Every question is kept in the portal database (ASSISTANT_DB_URL, else PUBLIC_DB_URL - the same
# cPanel database as the public portal's accounts), so a conversation can be reopened and the team
# can see what people ask, which answers failed and how often GPT fell back to the free models.
HISTORY_DB = os.environ.get("ASSISTANT_DB_URL") or os.environ.get("PUBLIC_DB_URL") or ""
HISTORY_SQL = """
CREATE TABLE IF NOT EXISTS assistant_chats (
    id              BIGSERIAL PRIMARY KEY,
    session_id      TEXT        NOT NULL,          -- one conversation (random id kept by the chat panel)
    visitor         TEXT,                          -- hashed browser + address; never the raw IP
    portal          TEXT,                          -- geohub (internal) | public
    question        TEXT        NOT NULL,
    had_image       BOOLEAN     NOT NULL DEFAULT false,
    model_choice    TEXT,                          -- auto | gpt | llama (what the person picked)
    provider        TEXT,                          -- who answered, e.g. "GPT (gpt-4o)"
    model           TEXT,
    notice          TEXT,                          -- set when GPT failed and a free model answered
    sql             TEXT,
    row_count       INTEGER,
    answer          TEXT,
    error           TEXT,
    engine          TEXT,                          -- postgis | files
    secs            REAL,
    result          TEXT,                          -- JSON: columns, first 100 rows, chart (to reopen a chat)
    feedback        SMALLINT,                      -- +1 / -1 from the thumbs in the chat
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS assistant_chats_session ON assistant_chats (session_id, created_at);
CREATE INDEX IF NOT EXISTS assistant_chats_created ON assistant_chats (created_at);
"""
_hist = {"ready": False, "off": None}


def _hist_conn():
    import pgdb
    conn = pgdb.connect(HISTORY_DB, timeout=8)
    if not _hist["ready"]:
        pgdb.run_script(conn, HISTORY_SQL)
        _hist["ready"] = True
    return conn


def _hist_run(sql, params=(), fetch=False):
    """One statement on the history database; None (and a log line) when it is not available."""
    if not HISTORY_DB or (_hist["off"] and time.time() < _hist["off"]):
        return None
    try:
        conn = _hist_conn()
        try:
            cur = conn.cursor()
            cur.execute(sql, params)
            out = cur.fetchall() if fetch else (cur.fetchone() if cur.description else None)
            cur.close()
            return out
        finally:
            conn.close()
    except Exception as e:                               # noqa: BLE001 - history must never break a chat
        print(f"[assistant] chat history unavailable ({type(e).__name__}: {e})")
        _hist["off"] = time.time() + 120
        return None


def _visitor(request):
    import hashlib
    raw = (request.headers.get("x-forwarded-for") or (request.client.host if request.client else "")) + "|" + \
        (request.headers.get("user-agent") or "")
    return hashlib.sha256(raw.encode()).hexdigest()[:20]


def save_chat(request, body, reply):
    session = str(body.get("session") or "")[:64] or "anonymous"
    result = {"columns": reply.get("columns"), "rows": (reply.get("rows") or [])[:100], "chart": reply.get("chart")}
    row = _hist_run(
        "INSERT INTO assistant_chats (session_id, visitor, portal, question, had_image, model_choice, provider, "
        "model, notice, sql, row_count, answer, error, engine, secs, result) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id",
        (session, _visitor(request), str(body.get("portal") or "")[:20] or None, str(body.get("q") or "")[:2000],
         bool(body.get("image")), body.get("model"), reply.get("provider"), reply.get("model"), reply.get("notice"),
         reply.get("sql"), len(reply.get("rows") or []), reply.get("answer"), reply.get("error"), reply.get("engine"),
         reply.get("secs"), json.dumps(result, default=str)[:200000]))
    return row[0] if row else None


# =================================================================== rate limit
_hits = {}
_hits_lock = threading.Lock()


def _rate(request):
    ip = (request.headers.get("x-forwarded-for") or (request.client.host if request.client else "?")).split(",")[0].strip()
    now = time.time()
    with _hits_lock:
        recent = [t for t in _hits.get(ip, []) if now - t < 3600]
        if len(recent) >= RATE:
            raise HTTPException(429, f"You have asked {RATE} questions in the last hour. Please try again later.")
        _hits[ip] = recent + [now]


# =================================================================== routes
@app.get("/health")
def health():
    gpt, free = _providers()
    return {"ok": True, "engine": engine(), "gpt": bool(gpt), "free": [p["label"] for p in free],
            "tables": len(catalogue())}


@app.get("/history")
def history(session: str, limit: int = 30, portal: str = ""):
    """The questions and answers of one conversation, oldest first (to reopen the chat panel).
    portal (geohub | public): only that portal's questions, so the two portals never share a chat."""
    where, args = "session_id = %s", [session[:64]]
    if portal in ("geohub", "public"):
        where += " AND coalesce(portal, 'geohub') = %s"
        args.append(portal)
    rows = _hist_run("SELECT id, question, answer, sql, provider, notice, error, engine, secs, result, feedback "
                     f"FROM assistant_chats WHERE {where} ORDER BY created_at DESC LIMIT %s",
                     (*args, max(1, min(limit, 100))), fetch=True) or []
    turns = []
    for r in reversed(rows):
        res = json.loads(r[9]) if r[9] else {}
        turns.append({"id": r[0], "q": r[1], "answer": r[2], "sql": r[3], "provider": r[4], "notice": r[5],
                      "error": r[6], "engine": r[7], "secs": r[8], "columns": res.get("columns") or [],
                      "rows": res.get("rows") or [], "chart": res.get("chart"), "feedback": r[10]})
    return {"session": session, "turns": turns, "stored": bool(HISTORY_DB)}


def _staff(request, admin=False):
    """The signed-in GeoHub account (same sign-in as the portal), or 401 / 403."""
    try:
        import auth_api
    except Exception:                                    # noqa: BLE001
        raise HTTPException(503, "GeoHub sign-in is not available on this server.")
    u = auth_api.session_from_environ({
        "HTTP_X_GEOHUB_SESSION": request.headers.get("x-geohub-session") or "",
        "HTTP_COOKIE": request.headers.get("cookie") or "", "QUERY_STRING": ""})
    if not u or u.get("disabled"):
        raise HTTPException(401, "Sign in to GeoHub to see the chat history.")
    if admin and not u.get("isAdmin"):
        raise HTTPException(403, "Only a GeoHub admin can delete chat history.")
    return u


@app.get("/chats")
def chats(request: Request, q: str = "", portal: str = "", status: str = "", limit: int = 10, offset: int = 0):
    """Every saved question, newest first, for the GeoHub "Chat history" page (signed-in staff).
    status: ok | error | fallback | liked | disliked"""
    _staff(request)
    if not HISTORY_DB:
        return {"total": 0, "rows": [], "stored": False}
    where, args = [], []
    if q.strip():
        where.append("(question ILIKE %s OR answer ILIKE %s OR provider ILIKE %s)")
        args += [f"%{q.strip()}%"] * 3
    if portal in ("geohub", "public"):
        where.append("portal = %s")
        args.append(portal)
    where.append({"ok": "error IS NULL", "error": "error IS NOT NULL", "fallback": "notice IS NOT NULL",
                  "liked": "feedback = 1", "disliked": "feedback = -1"}.get(status, "TRUE"))
    cond = " AND ".join(where)
    total = _hist_run(f"SELECT count(*) FROM assistant_chats WHERE {cond}", tuple(args)) or (0,)
    rows = _hist_run(
        f"SELECT id, created_at, session_id, visitor, portal, question, had_image, model_choice, provider, notice, "
        f"sql, row_count, answer, error, engine, secs, feedback FROM assistant_chats WHERE {cond} "
        f"ORDER BY created_at DESC LIMIT %s OFFSET %s",
        tuple(args) + (max(1, min(limit, 200)), max(0, offset)), fetch=True) or []
    keys = ["id", "createdAt", "session", "visitor", "portal", "question", "hadImage", "modelChoice", "provider",
            "notice", "sql", "rowCount", "answer", "error", "engine", "secs", "feedback"]
    return {"total": total[0], "stored": True,
            "rows": [dict(zip(keys, [r[0], r[1].isoformat() if hasattr(r[1], "isoformat") else r[1], *r[2:]])) for r in rows]}


@app.delete("/chats/{chat_id}")
def delete_chat(chat_id: int, request: Request):
    _staff(request, admin=True)
    _hist_run("DELETE FROM assistant_chats WHERE id = %s", (chat_id,))
    return {"deleted": chat_id}


@app.post("/feedback")
def feedback(body: dict = Body(...)):
    """Thumbs up / down on one answer: {id, value: 1 | -1}."""
    value = 1 if body.get("value") == 1 else -1 if body.get("value") == -1 else None
    _hist_run("UPDATE assistant_chats SET feedback = %s WHERE id = %s", (value, int(body.get("id") or 0)))
    return {"ok": True}


@app.get("/models")
def models():
    gpt, free = _providers()
    now = time.time()
    status = lambda p: "cooling down" if _down.get(p["id"], (0,))[0] > now else "ready"
    return {"default": "auto", "models": [
        {"id": "auto", "label": "Auto", "detail": "GPT first, free Llama / Qwen if GPT is unavailable",
         "available": bool(gpt or free)},
        {"id": "gpt", "label": gpt["label"] if gpt else "GPT", "detail": "Most accurate; reads images",
         "available": bool(gpt), "status": status(gpt) if gpt else "not configured"},
        {"id": "llama", "label": "Llama / Qwen (free)",
         "detail": ", ".join(p["label"] for p in free) or "not configured",
         "available": bool(free), "vision": any(p.get("vision") for p in free)},
    ], "engine": engine()}


@app.post("/ask")
def ask(request: Request, body: dict = Body(...)):
    _rate(request)
    started = time.time()
    question = str(body.get("q") or "").strip()[:1500]
    image = body.get("image") or None
    if image and (not isinstance(image, str) or not image.startswith("data:image/") or len(image) > 6_000_000):
        raise HTTPException(400, "Attach a PNG or JPEG image smaller than about 4 MB.")
    if not question and not image:
        raise HTTPException(400, "Ask a question.")
    choice = body.get("model") if body.get("model") in ("auto", "gpt", "llama") else "auto"
    chain = _chain(choice, bool(image))
    if not chain:
        raise HTTPException(503, "No language model is configured on this server yet.")

    eng = engine()
    tables = catalogue()
    try:                                       # Internal datasets / columns: GeoHub staff only
        staff = body.get("portal") == "geohub" and bool(_staff(request))
    except HTTPException:
        staff = False
    if not staff:
        tables = [{**t, "columns": [c for c in t["columns"] if c["name"] not in t.get("internalCols", ())],
                   "hidden": set(t.get("hidden") or ()) | set(t.get("internalCols") or ())}
                  for t in tables if not t.get("internal")]
    if eng == "files":
        bad = broken_layers()
        tables = [t for t in tables if (DATA / f"{t['name']}.geojson.gz").exists() and t["name"] not in bad]
    if not tables:
        raise HTTPException(503, "The catalogue could not be read, so there is nothing to query yet.")
    k = 6 if chain[0]["kind"] == "gpt" else 3
    picked = _route(question, tables, k)
    others = [t["name"] for t in tables if t not in picked]
    allowed = {t["name"].lower() for t in tables}

    msgs = _messages(question, image, body.get("history"), picked, others, eng)
    text, used, notes = _ask_models(chain, msgs, image=bool(image))
    plan = _json(text)
    sql, cols, rows, error = plan.get("sql"), [], [], None
    total_rows = 0

    if sql:
        for attempt in range(2):                         # one retry with the database's error
            try:
                safe = check_sql(sql, allowed)
                # Grouped answers must be complete: drop a LIMIT the question did not ask for ("top 5").
                if re.search(r"(?i)\bgroup\s+by\b", safe) and not re.search(
                        r"(?i)\b(top|first|last|largest|smallest|most|least|highest|lowest|\d+)\b", question):
                    safe = re.sub(r"(?is)\s+limit\s+\d+\s*(offset\s+\d+\s*)?$", "", safe)
                names = [t["name"] for t in tables if re.search(rf'\b{re.escape(t["name"])}\b', safe, re.I)]
                # a map answer may draw up to ASSISTANT_MAX_FEATURES features; tables stay at MAX_ROWS
                limit = MAX_FEATURES if re.search(r"(?i)\bas\s+\"?geojson\b", safe) else MAX_ROWS
                cols, rows, total_rows = (_run_postgis(safe, limit) if eng == "postgis"
                                          else _run_sqlite(safe, names, limit))
                # never return a Sensitive column, even if the query asked for it (SELECT *)
                hide = set().union(*[t.get("hidden") or set() for t in tables if t["name"] in names]) if names else set()
                if hide:
                    keep = [i for i, c in enumerate(cols) if c not in hide]
                    cols, rows = [cols[i] for i in keep], [[r[i] for i in keep] for r in rows]
                sql, error = safe, None
                break
            except Exception as e:                       # noqa: BLE001 - shown to the model, then the user
                error = str(e).strip().splitlines()[0][:300] if str(e).strip() else type(e).__name__
                if attempt:
                    break
                retry = msgs + [{"role": "assistant", "content": json.dumps(plan)},
                                {"role": "user", "content": f"That query failed: {error}\nReturn corrected JSON."}]
                text, used, more = _ask_models([used] + [p for p in chain if p is not used], retry)
                notes += more
                plan = _json(text)
                sql = plan.get("sql")
                if not sql:
                    break

    rows = [[_cell(v) for v in r] for r in rows]
    if "_geom" in cols and "geojson" not in cols:       # SELECT * on a layer file: draw it instead of printing it
        cols = ["geojson" if c == "_geom" else c for c in cols]
    cols, rows, geojson = _features(cols, rows)
    if sql and error:
        answer = f"I could not answer that from the data ({error}). Try naming the dataset or the place."
    elif sql and geojson and not cols:
        # only geometry came back: say what is on the map instead of asking the model about empty rows
        n = len(geojson["features"])
        what = plan.get("title") or "features"
        answer = (f"The map shows {n:,} {what}" + (f" (the first {n:,} of {total_rows:,})" if total_rows > n else "")
                  + ". Click a feature for its details, or ask for a breakdown, e.g. by district.")
    elif sql:
        try:
            answer, _, _ = _ask_models([used] + [p for p in chain if p is not used],
                                       _summary_messages(question, cols, rows, plan.get("title"), total_rows), json_mode=False)
        except HTTPException:
            answer = f"Found {len(rows)} row{'s' if len(rows) != 1 else ''}."
    else:
        answer = plan.get("answer") or "I can answer questions about the catalogued infrastructure datasets."
    notice = None
    if notes and used["kind"] == "free" and choice != "llama":
        notice = f"{notes[0]}, so {used['label']} answered instead."
    reply = {"answer": answer.strip(), "title": plan.get("title"), "sql": sql if not error else sql,
            "columns": cols, "rows": rows, "truncated": total_rows > len(rows), "totalRows": total_rows,
            "chart": _chart(plan.get("chart"), cols, rows) if rows else None, "geojson": geojson,
            "model": used["model"] if not image or not used.get("vision") else used["vision"],
            "provider": used["label"], "kind": used["kind"], "notice": notice, "error": error,
            "engine": eng, "tables": [t["name"] for t in picked], "secs": round(time.time() - started, 1)}
    reply["id"] = save_chat(request, body, reply)
    return reply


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
