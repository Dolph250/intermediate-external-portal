"""Where questions are answered: PostGIS, and exported layer files loaded into SQLite.
Moved from assistant_api.py."""
import gzip
import json
import math
import os
import re
import sqlite3
import threading
import time
from assistant_api import DATA, MAX_ROWS

LATE = ()

# The names this section defines; assistant_api re-exports them (assistant_api.<name> works).
__all__ = (
    '_pg_cfg', '_engine', 'engine', '_run_postgis', '_sq', '_sq_lock', 'R_EARTH', '_coords', '_hav',
    '_length_km', '_ring_area', '_area_km2', '_sqlite_type', '_DATE_NAME', '_date_columns', '_iso',
    '_sqlite_for', 'broken_layers', '_run_sqlite',
)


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
