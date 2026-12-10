"""Finding a dataset's layer: PostGIS tables, ArcGIS feature and image services.
Moved from map_routes.py."""
import re
import requests
import time
from fastapi import HTTPException
from map_routes import C, INFO_TTL, arcgis_sources

LATE = ()

# The names this section defines; map_routes re-exports them (map_routes.<name> works).
__all__ = (
    '_om_get', '_is_raster', '_PgFallback', '_access', '_agol_item', '_ext', '_TBL', '_SRC', '_TILES',
    'MAX_TILES', '_S', '_table', '_arcgis', '_arcgis_lookup', '_get', '_item_box', '_pg', '_pg_columns',
    '_sentinel_names', 'ROLE_WORDS', '_roles', '_presets', '_default_rgb', '_image_service_info',
)


# ------------------------------------------------------------------ compatibility
# These work with either layout of the project (Python services in server/ or at the root) and
# with older catalogue_api.py versions: whatever the catalogue API does not offer is done here.
def _om_get(path, **params):
    if C is not None and hasattr(C, "om"):
        return C.om(path, **params)
    import os
    base = (os.environ.get("OM_URL") or os.environ.get("OPENMETADATA_URL") or "http://localhost:8585/api/v1").rstrip("/")
    if not base.endswith("/api/v1"):
        base += "/api/v1"
    r = requests.get(base + path, params=params, timeout=60,
                     headers={"Authorization": f"Bearer {os.environ.get('OM_TOKEN', '')}"})
    if r.status_code == 404:
        raise HTTPException(404, f"{path.rsplit('/', 1)[-1]} is not in the catalogue.")
    r.raise_for_status()
    return r.json()


def _is_raster(t):
    try:
        import dataset_package
        return dataset_package.is_raster(t)
    except (ImportError, AttributeError):
        tags = {x.get("tagFQN") for x in t.get("tags") or []}
        if "DataType.Raster" in tags:
            return True
        return any("raster" in f"{c.get('dataType') or ''} {c.get('dataTypeDisplay') or ''}".lower()
                   for c in t.get("columns") or [])


class _PgFallback:
    """PostgreSQL from PG_HOST / PG_PORT / PG_USER / PG_PASSWORD (PG_DATABASE or the database
    named in the table's name: service.database.schema.table), for older access_api.py."""
    @staticmethod
    def schema_of(fqn):
        parts = (fqn or "").split(".")
        return parts[-2] if len(parts) >= 4 else "public"

    @staticmethod
    def is_postgres(fqn):
        import os
        return bool(os.environ.get("PG_PASSWORD"))

    @staticmethod
    def pg_connect(fqn=None):
        import os
        parts = (fqn or "").split(".")
        db = os.environ.get("PG_DATABASE") or os.environ.get("PG_DB") or (parts[1] if len(parts) >= 4 else "postgres")
        args = dict(host=os.environ.get("PG_HOST", "localhost"), port=int((os.environ.get("PG_PORT") or "5432").strip()),
                    user=os.environ.get("PG_USER", "postgres"), password=os.environ.get("PG_PASSWORD", ""), dbname=db)
        try:
            import psycopg2
            return psycopg2.connect(connect_timeout=20, **args)
        except ImportError:
            import pg8000.dbapi
            args["database"] = args.pop("dbname")
            return pg8000.dbapi.connect(timeout=20, **args)


def _access():
    try:
        import access_api as A
        if all(hasattr(A, f) for f in ("pg_connect", "is_postgres", "schema_of")):
            return A
    except ImportError:
        pass
    return _PgFallback


def _agol_item(src, item_id):
    url = f"{src.base}/sharing/rest/content/items/{item_id}"
    if C is not None and hasattr(C, "agol_call"):
        return C.agol_call("GET", url, src=src)
    return _get(url, src, arcgis_sources.token(src), timeout=60)


# ------------------------------------------------------------------ helpers
def _ext(t, name):
    v = (t.get("extension") or {}).get(name)
    return (v[0] if v else None) if isinstance(v, list) else v


_TBL = {}                                   # fqn -> (time, OpenMetadata table)
_SRC = {}                                   # fqn -> (time, (source, item, url))
_TILES = {}                                 # tile url -> (media type, bytes), most recent last
MAX_TILES = 3000
_S = requests.Session()                     # keeps connections to GeoHub open (much faster)
_S.mount("https://", requests.adapters.HTTPAdapter(pool_connections=8, pool_maxsize=24))
_S.mount("http://", requests.adapters.HTTPAdapter(pool_connections=8, pool_maxsize=24))


def _table(fqn):
    hit = _TBL.get(fqn)
    if hit and time.time() - hit[0] < INFO_TTL:
        return hit[1]
    t = _om_get(f"/tables/name/{fqn}", fields="columns,tags,extension")
    _TBL[fqn] = (time.time(), t)
    return t


def _arcgis(t):
    """(source, token, item, service url) of a catalogued ArcGIS layer, or None (cached 10 min)."""
    if arcgis_sources is None:
        return None
    key = t.get("fullyQualifiedName") or t.get("id")
    hit = _SRC.get(key)
    if hit and time.time() - hit[0] < INFO_TTL:
        if hit[1] is None:
            return None
        src, item, url = hit[1]
        try:
            return src, arcgis_sources.token(src), item, url
        except arcgis_sources.SignInError as e:
            raise HTTPException(400, str(e))
    a = _arcgis_lookup(t)
    _SRC[key] = (time.time(), None if a is None else (a[0], a[2], a[3]))
    return a


def _arcgis_lookup(t):
    item_id = _ext(t, "agolItemId")
    if not item_id and str(t.get("serviceType") or "").lower() in ("postgres", "postgresql", "postgis"):
        return None          # a database table without a GeoHub link: no slow search of GeoHub
    if not item_id:
        try:
            item_id = C.agol_item_id(t, heal=False) if hasattr(C, "agol_item_id") else None
        except Exception:
            item_id = None
    if not item_id:
        return None
    src = arcgis_sources.for_table(t)
    try:
        tok = arcgis_sources.token(src)
    except arcgis_sources.SignInError as e:
        raise HTTPException(400, str(e))
    item = _agol_item(src, item_id)
    url = (item.get("url") or "").rstrip("/")
    if not url:
        raise HTTPException(404, f"The ArcGIS item \"{item.get('title')}\" has no service, so nothing can be drawn.")
    return src, tok, item, url


def _get(url, src, tok, timeout=120, **params):
    """GET an ArcGIS address and return JSON (errors become sentences)."""
    try:
        r = _S.get(url, params={"f": "json", "token": tok, **params},
                         headers=arcgis_sources.headers(src), timeout=timeout)
        d = r.json()
    except requests.RequestException as e:
        raise HTTPException(504, f"Cannot reach {src.label} ({type(e).__name__}). Check the internet "
                                 "connection or VPN of the PC running the catalogue API.")
    except ValueError:
        raise HTTPException(502, f"{src.label} answered HTTP {r.status_code}, not data.")
    if isinstance(d, dict) and d.get("error"):
        raise HTTPException(502, f"{src.label}: {d['error'].get('message') or 'error'}")
    return d


def _item_box(item):
    e = item.get("extent") or []
    if len(e) == 2 and all(len(p) == 2 for p in e):
        return [e[0][0], e[0][1], e[1][0], e[1][1]]
    return None


def _pg(fqn):
    A = _access()
    if not A.is_postgres(fqn):
        return None
    try:
        return A, A.pg_connect(fqn), A.schema_of(fqn)
    except Exception as e:
        raise HTTPException(503, f"Could not connect to the database: {type(e).__name__}: {getattr(e, 'detail', e)}")


def _pg_columns(cur, schema, name):
    cur.execute("""SELECT column_name, udt_name FROM information_schema.columns
                   WHERE table_schema=%s AND table_name=%s ORDER BY ordinal_position""", (schema, name))
    return cur.fetchall()


def _sentinel_names(n):
    return ["B01", "B02", "B03", "B04", "B05", "B06", "B07", "B08", "B8A", "B09", "B11", "B12"][:n] if n in (12,) else None


# Colour names / band codes -> a role, to suggest RGB and offer presets (Sentinel-2, Landsat 8/9)
ROLE_WORDS = {                     # "B04", "red", "B04_red", "Red band" ... ("rededge" is not red)
    "red": r"^(b0?4|red)$|(?<![a-z])red(?![a-z])",
    "green": r"^(b0?3|green)$|(?<![a-z])green(?![a-z])",
    "blue": r"^(b0?2|blue)$|(?<![a-z])blue(?![a-z])",
    "nir": r"^(b0?8|nir)$|near[ _-]?infra|(?<![a-z])nir(?![a-z])",
    "swir1": r"^(b11|swir1)$|swir[ _-]?1",
    "swir2": r"^(b12|swir2)$|swir[ _-]?2",
}


def _roles(names):
    out = {}
    for i, n in enumerate(names, 1):
        s = str(n or "").strip().lower()
        for role, pat in ROLE_WORDS.items():
            if role not in out and re.search(pat, s):
                out[role] = i
    return out


def _presets(names, count):
    """Band combinations offered as buttons, like ArcGIS Pro's band combinations."""
    r = _roles(names)
    out = []
    def add(label, keys):
        if all(k in r for k in keys):
            out.append({"label": label, "bands": [r[k] for k in keys]})
    add("Natural colour", ["red", "green", "blue"])
    add("Colour infrared (vegetation)", ["nir", "red", "green"])
    add("Agriculture", ["swir1", "nir", "blue"])
    add("Short-wave infrared", ["swir2", "nir", "red"])
    add("Land / water", ["nir", "swir1", "red"])
    if not out and count >= 3:
        out.append({"label": "Bands 1-2-3", "bands": [1, 2, 3]})
    return out


def _default_rgb(names, count):
    p = _presets(names, count)
    if p:
        return p[0]["bands"]
    return [1, 2, 3] if count >= 3 else [1]


def _image_service_info(url, src, tok, timeout=120):
    svc = _get(url, src, tok, timeout=timeout)
    if "bandCount" not in svc and "pixelType" not in svc:
        raise HTTPException(404, "not an image service")
    n = int(svc.get("bandCount") or 1)
    names = list(svc.get("bandNames") or [])
    if len(names) < n:
        try:
            kp = _get(f"{url}/keyProperties", src, tok, timeout=30)
            names = [b.get("BandName") for b in (kp.get("BandProperties") or [])] or names
        except HTTPException:
            pass
    names = (names + [None] * n)[:n]
    mins, maxs = svc.get("minValues") or [], svc.get("maxValues") or []
    return dict(kind="raster", service="image", canChooseBands=True, pixelType=svc.get("pixelType"),
                cellSize=[svc.get("pixelSizeX"), svc.get("pixelSizeY")],
                bands=[{"index": i, "name": names[i - 1] or f"Band {i}",
                        "min": mins[i - 1] if i - 1 < len(mins) else None,
                        "max": maxs[i - 1] if i - 1 < len(maxs) else None} for i in range(1, n + 1)])
