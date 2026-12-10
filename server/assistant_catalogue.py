"""What the assistant knows of the catalogue: public datasets, their columns and the schema text it is given.
Moved from assistant_api.py."""
import html
import os
import re
import requests
import threading
import time
from assistant_api import OM, OM_TOKEN, SCHEMAS

# Defined further down assistant_api.py (or in a later section); assistant_api fills these in
# (see _wire there), so they are the same objects assistant_api itself uses.
LATE = ('_DATE_NAME', '_sq_lock', '_sqlite_for', 'engine')
_DATE_NAME = None
_sq_lock = None
_sqlite_for = None
engine = None

# The names this section defines; assistant_api re-exports them (assistant_api.<name> works).
__all__ = (
    '_cat', '_cat_lock', '_plain', '_HIDDEN', '_INTERNAL', '_hidden_tag', '_internal_tag', 'catalogue',
    'SYNONYMS', 'GEOM_TYPES', '_route', '_file_columns', '_schema_text',
)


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
