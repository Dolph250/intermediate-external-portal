"""
map_routes.py - what "View map" shows, served by the catalogue API (port 8010, /portal-api/map/...).

    GET /map/info?fqn=...          kind (vector | raster | table), where the data lives, extent,
                                   and for images every band (number, name, min, max) and a
                                   suggested RGB combination
    GET /map/features?fqn=...      vector data as GeoJSON (WGS 84)       &limit=5000&bbox=w,s,e,n
    GET /map/image?fqn=...         an image of a raster as PNG, with the bands you choose
                                   &bands=4,3,2   (one band = grey, three = red, green, blue)
                                   &stretch=percent|stddev|minmax|none   &dra=1 (stretch on the view)
                                   &bbox=xmin,ymin,xmax,ymax (EPSG:3857) &size=w,h   (ArcGIS images)

Where the data comes from:
  * layers catalogued from GeoHub / ArcGIS Online (agolItemId): read live with the server's
    account (arcgis_sources.py): feature layers -> query; image services -> exportImage with
    bandIds and a Stretch rendering rule, as ArcGIS Pro does; map image layers -> export
  * PostGIS tables: geometry -> GeoJSON; raster -> read once into a display cache
    (raster_preview.py), then any bands / stretch are drawn from memory in a fraction of a second

catalogue_api.py binds this module (bind()) and mounts the router under /api and /portal-api.
"""
import json
import math
import re
import time

import requests
from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response

import raster_preview

try:                                        # GeoHub / ArcGIS layers (optional: PostGIS works without it)
    import arcgis_sources
except ImportError:
    arcgis_sources = None
    print("[map] arcgis_sources.py not found next to map_routes.py: GeoHub layers cannot be drawn, "
          "PostGIS tables can.", flush=True)

router = APIRouter()
C = None                                   # the catalogue_api module (om, agol_call, ...)
MAX_FEATURES = 100000
MAX_PX = 2048                              # longest side of a PostGIS raster image
_INFO = {}                                 # fqn -> (time, info)
_PNG = {}                                  # postgis image cache
INFO_TTL = 600


def bind(module):
    global C
    C = module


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


# ------------------------------------------------------------------ info
@router.get("/map/info")
def map_info(fqn: str):
    hit = _INFO.get(fqn)
    if hit and time.time() - hit[0] < INFO_TTL:
        return hit[1]
    t = _table(fqn)
    raster = _is_raster(t)
    info = {"fqn": fqn, "title": t.get("displayName") or t.get("name"), "kind": "table", "source": None,
            "extent": None, "bands": [], "defaultBands": [], "presets": [], "canChooseBands": False}
    a = _arcgis(t)
    if a:
        src, tok, item, url = a
        info.update(source=src.key, sourceLabel=src.label, extent=_item_box(item))
        if url.endswith("ImageServer"):
            info.update(_image_service_info(url, src, tok))
        elif raster or (item.get("type") == "Map Service" and not re.search(r"/FeatureServer", url)):
            # a map image layer: is the same image also published as an image service? Then use
            # that one, so the bands can be chosen (as in ArcGIS Pro).
            sib = re.sub(r"/MapServer(/\d+)?$", "/ImageServer", url)
            img = None
            if sib != url:
                try:
                    img = _image_service_info(sib, src, tok, timeout=20)
                except HTTPException:
                    img = None
            if img:
                info.update(img, imageUrl=sib)
            else:
                tiled = False
                try:
                    svc = _get(url, src, tok, timeout=30)
                    wkid = ((svc.get("tileInfo") or {}).get("spatialReference") or {}).get("latestWkid") \
                        or ((svc.get("tileInfo") or {}).get("spatialReference") or {}).get("wkid")
                    tiled = bool(svc.get("singleFusedMapCache")) and wkid in (3857, 102100, 102113)
                except HTTPException:
                    pass
                info.update(kind="raster", service="map", canChooseBands=False, tiled=tiled,
                            note="This image is published only as a map image layer: ArcGIS sends it "
                                 "already coloured, so its bands cannot be chosen. Publish it also as an "
                                 "image service (or enable the Image capability) to choose bands.")
        else:
            lurl = arcgis_sources.layer_url(url, t)
            lyr = _get(lurl, src, tok, timeout=60)
            info.update(kind="vector" if lyr.get("geometryType") else "table",
                        geometryType=(lyr.get("geometryType") or "").replace("esriGeometry", ""),
                        layerName=lyr.get("name"))
    else:
        pg = _pg(fqn)
        if not pg:
            info["note"] = "This table is not in PostGIS and not linked to an ArcGIS layer, so it has no map."
        else:
            A, conn, schema = pg
            name = t["name"]
            try:
                cur = conn.cursor()
                cur.execute("SET statement_timeout = 60000")
                cols = _pg_columns(cur, schema, name)
                rast = next((c for c, u in cols if u == "raster"), None)
                geom = next((c for c, u in cols if u in ("geometry", "geography")), None)
                info["source"] = "postgis"
                if rast:
                    info.update(_pg_raster_info(cur, schema, name, rast, fqn))
                    # start reading the image now, while the user looks at the band list
                    raster_preview.warm(fqn, lambda: A.pg_connect(fqn), schema, name, rast)
                elif geom:
                    # extent of the boxes in the table's own projection, then ONE box projected
                    # (instead of projecting every geometry); type and count from the statistics
                    g = f'"{geom}"::geometry'
                    cur.execute(f"""SELECT ST_XMin(e), ST_YMin(e), ST_XMax(e), ST_YMax(e) FROM (
                                      SELECT CASE WHEN s IN (0, 4326) THEN b ELSE ST_Transform(ST_SetSRID(b, s), 4326) END e
                                      FROM (SELECT ST_Extent({g})::geometry b, min(ST_SRID({g})) s
                                            FROM "{schema}"."{name}") q) r""")
                    x1, y1, x2, y2 = cur.fetchone()
                    cur.execute(f'SELECT GeometryType({g}) FROM "{schema}"."{name}" WHERE {g} IS NOT NULL LIMIT 1')
                    row = cur.fetchone()
                    cur.execute("SELECT reltuples::bigint FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                                "WHERE n.nspname = %s AND c.relname = %s", (schema, name))
                    est = cur.fetchone()
                    info.update(kind="vector", count=int(est[0]) if est and est[0] and est[0] > 0 else None,
                                geometryType=row[0] if row else None,
                                extent=[x1, y1, x2, y2] if x1 is not None else None)
            finally:
                conn.close()
    if info["kind"] == "raster" and info["bands"]:
        names = [b["name"] for b in info["bands"]]
        info["presets"] = _presets(names, len(names))
        info["defaultBands"] = _default_rgb(names, len(names))
    _INFO[fqn] = (time.time(), info)
    return info


def _pg_raster_info(cur, schema, name, rast, fqn=None):
    r, tb = f'"{rast}"', f'"{schema}"."{name}"'
    cur.execute(f"""SELECT max(ST_NumBands({r})), min(ST_SRID({r})),
                           ST_AsGeoJSON(ST_Transform(ST_SetSRID(ST_Extent(ST_Envelope({r}))::geometry,
                                        min(ST_SRID({r}))), 4326), 6),
                           min(ST_ScaleX({r})), min(abs(ST_ScaleY({r})))
                    FROM {tb} WHERE {r} IS NOT NULL""")
    n, srid, box, px, py = cur.fetchone()
    n = int(n or 0)
    names = [None] * n
    try:                                       # load_raster.py writes "Bands: 1 B01, 2 B02, ..."
        cur.execute("""SELECT col_description(c.oid, a.attnum) FROM pg_class c
                       JOIN pg_namespace s ON s.oid = c.relnamespace
                       JOIN pg_attribute a ON a.attrelid = c.oid
                       WHERE s.nspname=%s AND c.relname=%s AND a.attname=%s""", (schema, name, rast))
        row = cur.fetchone()
        for m in re.finditer(r"(\d+)\s+([^,;]+)", (row and row[0] or "").split("Bands:", 1)[-1]):
            i = int(m.group(1))
            if 1 <= i <= n:
                names[i - 1] = m.group(2).strip()
    except Exception:
        cur.connection.rollback() if hasattr(cur, "connection") else None
    if not any(names) and n == 12:
        names = _sentinel_names(12)
    # min / max per band: from the display cache when it exists (instant); otherwise from a few
    # tiles in ONE query (reading every tile 13 times took most of the time before the image)
    stats = None
    hit = raster_preview.peek(fqn) if fqn else None
    if hit is not None and hit["data"].shape[2] == n:
        stats = raster_preview.band_stats(hit)
    if stats is None and n:
        try:
            cols = ", ".join(f"(ST_SummaryStats({r}, {i}, true)).min, (ST_SummaryStats({r}, {i}, true)).max"
                             for i in range(1, n + 1))
            cur.execute(f"SELECT {cols} FROM (SELECT {r} FROM {tb} WHERE {r} IS NOT NULL LIMIT 16) q")
            rows = cur.fetchall()
            stats = []
            for i in range(n):
                los = [row[2 * i] for row in rows if row[2 * i] is not None]
                his = [row[2 * i + 1] for row in rows if row[2 * i + 1] is not None]
                stats.append((min(los) if los else None, max(his) if his else None))
        except Exception:
            try:
                cur.connection.rollback()
            except Exception:
                pass
            stats = [(None, None)] * n
    bands = [{"index": i, "name": names[i - 1] or f"Band {i}", "min": stats[i - 1][0], "max": stats[i - 1][1]}
             for i in range(1, n + 1)]
    try:
        g = json.loads(box) if box else None
        xs = [p[0] for p in g["coordinates"][0]]
        ys = [p[1] for p in g["coordinates"][0]]
        extent = [min(xs), min(ys), max(xs), max(ys)]
    except Exception:
        extent = None
    return {"kind": "raster", "service": "postgis", "canChooseBands": True, "bands": bands,
            "extent": extent, "srid": srid, "cellSize": [px, py]}


# ------------------------------------------------------------------ features
# Vector data is kept compressed (gzip) in memory AND on disk (server/.map_cache/features), so it
# opens at once, also after a restart:
#   PostGIS tables: re-read only when the table changed (its size on disk changed)
#   GeoHub layers:  the saved copy is shown at once and refreshed in the background every 5 min
_FEAT = {}                                  # key -> dict(time, sig, body gzip)
FEAT_TTL = 300
_REFRESHING = set()


def _send_json(request, gz, extra=None):
    """Answer gzip-compressed JSON (10x smaller for GeoJSON) when the browser accepts it."""
    headers = {"Cache-Control": "no-store", **(extra or {})}
    if "gzip" in (request.headers.get("accept-encoding") or ""):
        return Response(gz, media_type="application/json", headers={**headers, "Content-Encoding": "gzip"})
    import gzip
    return Response(gzip.decompress(gz), media_type="application/json", headers=headers)


def _feat_path(key):
    import hashlib
    name = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in key[0])[:120]
    tag = hashlib.md5(repr(key).encode()).hexdigest()[:10]
    import os
    return os.path.join(raster_preview.CACHE_DIR, "features", f"{name}_{tag}")


def _feat_get(key):
    hit = _FEAT.get(key)
    if hit is not None:
        return hit
    p = _feat_path(key)
    try:
        with open(p + ".json", encoding="utf-8") as f:
            meta = json.load(f)
        with open(p + ".gz", "rb") as f:
            hit = {"time": meta.get("time", 0), "sig": meta.get("sig"), "body": f.read()}
        _FEAT[key] = hit
        return hit
    except (OSError, ValueError):
        return None


def _feat_put(key, gz, sig=None):
    import os
    hit = {"time": time.time(), "sig": sig, "body": gz}
    _FEAT[key] = hit
    if len(_FEAT) > 60:
        _FEAT.pop(next(iter(_FEAT)))
    p = _feat_path(key)
    try:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p + ".gz.tmp", "wb") as f:
            f.write(gz)
        os.replace(p + ".gz.tmp", p + ".gz")
        with open(p + ".json", "w", encoding="utf-8") as f:
            json.dump({"time": hit["time"], "sig": sig, "fqn": key[0]}, f)
    except OSError as e:
        print(f"[map] could not save the features cache ({e})", flush=True)
    return hit


def _arcgis_fc(t, a, box, limit):
    """All features of a GeoHub layer as gzip GeoJSON (pages fetched 6 at a time)."""
    import gzip
    t0 = time.time()
    src, tok, item, url = a
    lurl = arcgis_sources.layer_url(url, t)
    base = {"where": "1=1", "outFields": "*", "outSR": 4326, "returnGeometry": "true"}
    if box:
        base.update(geometry=",".join(map(str, box)), geometryType="esriGeometryEnvelope", inSR=4326,
                    spatialRel="esriSpatialRelIntersects")
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=2) as pool:        # count and page size at the same time
        fc = pool.submit(_get, f"{lurl}/query", src, tok, 60, returnCountOnly="true",
                         **{k: v for k, v in base.items() if k not in ("outFields", "outSR", "returnGeometry")})
        fl = pool.submit(_get, lurl, src, tok, 60)
        try:
            total = fc.result().get("count")
        except HTTPException:
            total = None
        try:
            page = int(fl.result().get("maxRecordCount") or 2000)
        except HTTPException:
            page = 2000
    page = max(100, min(page, 2000))
    want = min(limit, total) if total is not None else limit

    def fetch(offset):
        d = _get(f"{lurl}/query", src, tok, **{**base, "resultOffset": offset,
                                                "resultRecordCount": min(page, want - offset), "f": "geojson",
                                                "geometryPrecision": 6})
        return d.get("features") or []
    feats = []
    if total is None:                          # count unknown: page one after the other
        while len(feats) < want:
            batch = fetch(len(feats))
            feats += batch
            if len(batch) < min(page, want - len(feats) + len(batch)):
                break
    else:                                      # pages in parallel (6 at a time)
        with ThreadPoolExecutor(max_workers=6) as pool:
            for batch in pool.map(fetch, range(0, want, page)):
                feats += batch
    body = json.dumps({"type": "FeatureCollection", "features": feats, "numberReturned": len(feats),
                       "numberMatched": total, "source": src.label}, separators=(",", ":")).encode()
    gz = gzip.compress(body, 5)
    print(f"[map] {t.get('name')}: {len(feats)} features from {src.label} in {time.time() - t0:.1f}s "
          f"({len(body) // 1024} KB, {len(gz) // 1024} KB sent)", flush=True)
    return gz


def _refresh_later(key, make):
    if key in _REFRESHING:
        return
    _REFRESHING.add(key)

    def run():
        try:
            _feat_put(key, make())
        except Exception as e:  # noqa: BLE001
            print(f"[map] background refresh of {key[0]} failed: {type(e).__name__}: {e}", flush=True)
        finally:
            _REFRESHING.discard(key)
    import threading
    threading.Thread(target=run, daemon=True).start()


@router.get("/map/features")
def map_features(request: Request, fqn: str, limit: int = Query(50000, ge=1), bbox: str = None):
    import gzip
    limit = min(limit, MAX_FEATURES)
    box = None
    if bbox:
        try:
            box = [float(v) for v in bbox.split(",")]
            assert len(box) == 4
        except (ValueError, AssertionError):
            raise HTTPException(400, "bbox must be west,south,east,north in degrees")
    key = (fqn, limit, bbox)
    t0 = time.time()
    t = _table(fqn)
    a = _arcgis(t)
    if a:
        if a[3].endswith("ImageServer"):
            raise HTTPException(409, "This dataset is an image; use /map/image.")
        hit = _feat_get(key)
        if hit is not None:                       # saved copy at once; refresh it when old
            if time.time() - hit["time"] >= FEAT_TTL:
                _refresh_later(key, lambda: _arcgis_fc(t, _arcgis(t), box, limit))
            return _send_json(request, hit["body"])
        return _send_json(request, _feat_put(key, _arcgis_fc(t, a, box, limit))["body"])

    pg = _pg(fqn)
    if not pg:
        raise HTTPException(404, "This table has no map data (not in PostGIS, not linked to ArcGIS).")
    A, conn, schema = pg
    name = t["name"]
    tb = f'"{schema}"."{name}"'
    try:
        cur = conn.cursor()
        cur.execute("SET statement_timeout = 300000")
        hit = _FEAT.get(key)
        if hit and time.time() - hit["time"] < 60:
            return _send_json(request, hit["body"])
        cur.execute(f"SELECT pg_total_relation_size('{tb}'::regclass)")
        sig = cur.fetchone()[0]
        hit = _feat_get(key)
        if hit and hit["sig"] == sig:              # table unchanged: send the copy made before
            hit["time"] = time.time()
            return _send_json(request, hit["body"])
        cols = _pg_columns(cur, schema, name)
        geom = next((c for c, u in cols if u in ("geometry", "geography")), None)
        if not geom:
            raise HTTPException(409, "This table has no geometry column, so it cannot be drawn.")
        props = [c for c, u in cols if u not in ("geometry", "geography", "raster", "bytea")]
        g = f'"{geom}"::geometry'
        g4326 = f"(CASE WHEN ST_SRID({g}) IN (0, 4326) THEN {g} ELSE ST_Transform({g}, 4326) END)"
        where, args = "", []
        if box:
            where = f"WHERE {g4326} && ST_MakeEnvelope(%s, %s, %s, %s, 4326)"
            args = box
        sel = ", ".join(f'"{c}"' for c in props)
        # the whole FeatureCollection is written by PostgreSQL (much faster than row by row in Python);
        # lines and polygons lose only vertices closer than ~0.5 m
        gsel = (f"CASE WHEN GeometryType({g4326}) LIKE '%%POINT' THEN {g4326} "
                f"ELSE ST_SimplifyPreserveTopology({g4326}, 0.000005) END AS __geom")
        try:
            cur.execute(f"""SELECT coalesce(json_agg(ST_AsGeoJSON(q.*, '__geom', 6)::json), '[]'::json)::text, count(*)
                            FROM (SELECT {sel + ', ' if sel else ''}{gsel} FROM {tb} {where} LIMIT %s) q""",
                        (*args, limit))
            feats_json, n = cur.fetchone()
        except Exception:                          # PostGIS 2: no ST_AsGeoJSON(record)
            conn.rollback()
            cur = conn.cursor()
            cur.execute(f'SELECT {sel + ", " if sel else ""}ST_AsGeoJSON({g4326}, 6) FROM {tb} {where} LIMIT %s',
                        (*args, limit))
            rows = cur.fetchall()
            feats = []
            for r in rows:
                pr = {c: (v if isinstance(v, (str, int, float, bool)) or v is None else str(v))
                      for c, v in zip(props, r[:-1])}
                feats.append({"type": "Feature", "properties": pr, "geometry": json.loads(r[-1]) if r[-1] else None})
            feats_json, n = json.dumps(feats, separators=(",", ":")), len(feats)
        if n < limit and not box:
            total = n
        else:
            cur.execute(f"SELECT count(*) FROM {tb}")
            total = cur.fetchone()[0]
    finally:
        conn.close()
    body = ('{"type":"FeatureCollection","features":' + feats_json
            + f',"numberReturned":{n},"numberMatched":{total},"source":"PostGIS"}}').encode()
    gz = gzip.compress(body, 5)
    _feat_put(key, gz, sig)
    print(f"[map] {name}: {n} features from PostGIS in {time.time() - t0:.1f}s "
          f"({len(body) // 1024} KB, {len(gz) // 1024} KB sent)", flush=True)
    return _send_json(request, gz)


# ------------------------------------------------------------------ features, page by page
# The map asks for a small first page (drawn at once), then the rest in bigger pages, so features
# appear immediately and fill in while the rest loads.
#   PostGIS: pages follow the table's physical order (ctid): each page starts where the previous
#            one ended, without re-reading earlier rows (fast even deep into big tables)
#   GeoHub:  pages are resultOffset ranges; one call may fetch several GeoHub pages in parallel
_ALAYER = {}                                # fqn -> (time, layer url, page size, total)


def _arcgis_meta(fqn, t, a, refresh=False):
    hit = _ALAYER.get(fqn)
    if hit and not refresh and time.time() - hit[0] < FEAT_TTL:
        return hit[1:]
    src, tok, item, url = a
    lurl = arcgis_sources.layer_url(url, t)
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=2) as pool:
        fc = pool.submit(_get, f"{lurl}/query", src, tok, 60, where="1=1", returnCountOnly="true")
        fl = pool.submit(_get, lurl, src, tok, 60)
        try:
            total = fc.result().get("count")
        except HTTPException:
            total = None
        try:
            page = int(fl.result().get("maxRecordCount") or 2000)
        except HTTPException:
            page = 2000
    page = max(100, min(page, 2000))
    _ALAYER[fqn] = (time.time(), lurl, page, total)
    return lurl, page, total


def _arcgis_page(fqn, t, a, offset, limit):
    import gzip
    t0 = time.time()
    src, tok, item, url = a
    lurl, page, total = _arcgis_meta(fqn, t, a, refresh=(offset == 0))
    base = {"where": "1=1", "outFields": "*", "outSR": 4326, "returnGeometry": "true", "f": "geojson",
            "geometryPrecision": 6}
    end = offset + limit if total is None else min(offset + limit, total)

    def fetch(o):
        d = _get(f"{lurl}/query", src, tok, **{**base, "resultOffset": o, "resultRecordCount": min(page, end - o)})
        return d.get("features") or []
    feats = []
    if total is None:
        while offset + len(feats) < end:
            batch = fetch(offset + len(feats))
            feats += batch
            if len(batch) < page:
                break
        nxt = offset + len(feats) if len(feats) >= limit else None
    else:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=6) as pool:
            for batch in pool.map(fetch, range(offset, end, page)):
                feats += batch
        nxt = end if end < total else None
    body = json.dumps({"type": "FeatureCollection", "features": feats, "numberReturned": len(feats),
                       "numberMatched": total, "next": None if nxt is None else str(nxt),
                       "source": src.label}, separators=(",", ":")).encode()
    print(f"[map] {t.get('name')}: features {offset}-{offset + len(feats)} of {total} from {src.label} "
          f"in {time.time() - t0:.1f}s", flush=True)
    return gzip.compress(body, 5)


@router.get("/map/features/page")
def map_features_page(request: Request, fqn: str, after: str = "", limit: int = Query(10000, ge=1)):
    import gzip
    limit = min(limit, 20000)
    key = (fqn, "page", after, limit)
    t0 = time.time()
    t = _table(fqn)
    a = _arcgis(t)
    if a:
        if a[3].endswith("ImageServer"):
            raise HTTPException(409, "This dataset is an image; use /map/image.")
        try:
            offset = int(after or 0)
        except ValueError:
            raise HTTPException(400, "after must be the 'next' value of the previous page")
        hit = _feat_get(key)
        if hit is not None:                       # saved copy at once; refresh it when old
            if time.time() - hit["time"] >= FEAT_TTL:
                _refresh_later(key, lambda: _arcgis_page(fqn, t, _arcgis(t), offset, limit))
            return _send_json(request, hit["body"])
        return _send_json(request, _feat_put(key, _arcgis_page(fqn, t, a, offset, limit))["body"])

    pg = _pg(fqn)
    if not pg:
        raise HTTPException(404, "This table has no map data (not in PostGIS, not linked to ArcGIS).")
    A, conn, schema = pg
    name = t["name"]
    tb = f'"{schema}"."{name}"'
    start = after or "(0,0)"
    if not re.fullmatch(r"\(\d+,\d+\)", start):
        raise HTTPException(400, "after must be the 'next' value of the previous page")
    try:
        cur = conn.cursor()
        cur.execute("SET statement_timeout = 300000")
        cur.execute(f"SELECT pg_total_relation_size('{tb}'::regclass)")
        sig = cur.fetchone()[0]
        hit = _feat_get(key)
        if hit and hit["sig"] == sig:              # table unchanged: send the copy made before
            return _send_json(request, hit["body"])
        cols = _pg_columns(cur, schema, name)
        geom = next((c for c, u in cols if u in ("geometry", "geography")), None)
        if not geom:
            raise HTTPException(409, "This table has no geometry column, so it cannot be drawn.")
        props = [c for c, u in cols if u not in ("geometry", "geography", "raster", "bytea")]
        g = f'"{geom}"::geometry'
        g4326 = f"(CASE WHEN ST_SRID({g}) IN (0, 4326) THEN {g} ELSE ST_Transform({g}, 4326) END)"
        sel = ", ".join(f'"{c}"' for c in props)
        gsel = (f"CASE WHEN GeometryType({g4326}) LIKE '%%POINT' THEN {g4326} "
                f"ELSE ST_SimplifyPreserveTopology({g4326}, 0.000005) END AS __geom")
        cur.execute(f"""WITH page AS (SELECT ctid AS __t, {sel + ', ' if sel else ''}{gsel} FROM {tb}
                                      WHERE ctid > %s::tid ORDER BY ctid LIMIT %s)
                        SELECT (SELECT coalesce(json_agg(ST_AsGeoJSON(x.*, '__geom', 6)::json), '[]'::json)::text
                                FROM (SELECT {sel + ', ' if sel else ''}__geom FROM page) x),
                               (SELECT count(*) FROM page),
                               (SELECT p.__t FROM page p ORDER BY p.__t DESC LIMIT 1)::text""", (start, limit))
        feats_json, n, last = cur.fetchone()
        total = None
        if not after:                             # how many in all (for "12,000 of 100,000")
            cur.execute("SELECT reltuples::bigint FROM pg_class c JOIN pg_namespace s ON s.oid = c.relnamespace "
                        "WHERE s.nspname = %s AND c.relname = %s", (schema, name))
            row = cur.fetchone()
            total = int(row[0]) if row and row[0] and row[0] > 0 else None
            if total is None or n < limit:
                if n < limit:
                    total = n
                else:
                    cur.execute(f"SELECT count(*) FROM {tb}")
                    total = cur.fetchone()[0]
    finally:
        conn.close()
    nxt = last if n >= limit else None
    body = ('{"type":"FeatureCollection","features":' + feats_json
            + f',"numberReturned":{n},"numberMatched":{json.dumps(total)},"next":{json.dumps(nxt)},'
            + '"source":"PostGIS"}').encode()
    gz = gzip.compress(body, 5)
    _feat_put(key, gz, sig)
    print(f"[map] {name}: page after {start}: {n} features in {time.time() - t0:.2f}s", flush=True)
    return _send_json(request, gz)


# ------------------------------------------------------------------ images
# ArcGIS Stretch raster function: StretchType 0 none, 3 standard deviation, 5 minimum-maximum, 6 percent clip
STRETCH = {"none": None, "stddev": 3, "minmax": 5, "percent": 6}


def _bands_arg(bands, count):
    try:
        b = [int(x) for x in str(bands or "").split(",") if x.strip()]
    except ValueError:
        raise HTTPException(400, "bands must be band numbers, e.g. 4,3,2")
    if not b:
        raise HTTPException(400, "choose one band (grey) or three bands (red, green, blue)")
    if len(b) not in (1, 3):
        raise HTTPException(400, "choose one band (grey) or three bands (red, green, blue)")
    if count and any(x < 1 or x > count for x in b):
        raise HTTPException(400, f"band numbers go from 1 to {count}")
    return b if len(b) == 3 else [b[0]] * 3


@router.get("/map/image")
def map_image(fqn: str, bands: str = "", stretch: str = "percent", dra: int = 0,
              bbox: str = None, size: str = "1024,768", clip: float = 2.0, sd: float = 2.0):
    if stretch not in STRETCH:
        raise HTTPException(400, f"stretch is one of {', '.join(STRETCH)}")
    info = map_info(fqn)
    if info["kind"] != "raster":
        raise HTTPException(409, "This dataset is not an image.")
    t = _table(fqn)
    if info.get("service") in ("image", "map"):
        if not bbox:
            raise HTTPException(400, "bbox (EPSG:3857) and size are needed for ArcGIS images")
        try:
            w, h = [max(1, min(4096, int(float(v)))) for v in size.split(",")]
        except ValueError:
            raise HTTPException(400, "size must be width,height in pixels")
        media, body = _arcgis_picture(info, t, bands, stretch, dra, bbox, w, h, clip, sd, "png32")
        return Response(body, media_type=media, headers={"Cache-Control": "private, max-age=300"})

    # PostGIS raster: the whole image once, in Web Mercator, with its bounds in a header
    b = _bands_arg(bands or ",".join(map(str, info["defaultBands"])), len(info["bands"]))
    img, media, bounds, quality = _pg_png(t, fqn, b, stretch, clip, sd)   # drawn from the display cache
    return Response(img, media_type=media,
                    headers={"X-Image-Bounds": ",".join(f"{v:.7f}" for v in bounds),
                             "X-Image-Quality": quality,
                             "Access-Control-Expose-Headers": "X-Image-Bounds, X-Image-Quality",
                             "Cache-Control": "no-store"})


def _arcgis_picture(info, t, bands, stretch, dra, bbox, w, h, clip, sd, fmt):
    """exportImage (image services: chosen bands + stretch) or export (map image layers)."""
    src, tok, item, url = _arcgis(t)
    params = {"bbox": bbox, "bboxSR": 3857, "imageSR": 3857, "size": f"{w},{h}",
              "format": fmt, "transparent": "true", "f": "image", "token": tok}
    if info["service"] == "image":
        url = info.get("imageUrl") or url
        b = _bands_arg(bands or ",".join(map(str, info["defaultBands"])), len(info["bands"]))
        params["bandIds"] = ",".join(str(x - 1) for x in b)          # ArcGIS counts bands from 0
        st = STRETCH[stretch]
        if st is not None:
            args = {"StretchType": st, "Min": 0, "Max": 255, "DRA": bool(dra), "UseGamma": False}
            if st == 6:
                args.update(MinPercent=clip, MaxPercent=clip)
            if st == 3:
                args["NumberOfStandardDeviations"] = sd
            params["renderingRule"] = json.dumps({"rasterFunction": "Stretch", "rasterFunctionArguments": args,
                                                  "variableName": "Raster", "outputPixelType": "U8"})
        params["noDataInterpretation"] = "esriNoDataMatchAny"
        endpoint = f"{url}/exportImage"
    else:
        lid = arcgis_sources.layer_of(t)
        params.update(layers=f"show:{lid}", dpi=96)
        endpoint = re.sub(r"/MapServer/\d+$", "/MapServer", url) + "/export"
    try:
        r = _S.get(endpoint, params=params, headers=arcgis_sources.headers(src), timeout=120)
    except requests.RequestException as e:
        raise HTTPException(504, f"Cannot reach {src.label} ({type(e).__name__}).")
    media = (r.headers.get("Content-Type") or "").split(";")[0]
    if r.status_code != 200 or not media.startswith("image/"):
        try:
            msg = (r.json().get("error") or {}).get("message")
        except ValueError:
            msg = f"HTTP {r.status_code}"
        raise HTTPException(502, f"{src.label} did not return an image ({msg}).")
    return media, r.content


_EMPTY_PNG = raster_preview._png(__import__("numpy").zeros((1, 1, 4), "uint8"))   # transparent
R_EARTH = 6378137.0
HALF = math.pi * R_EARTH


@router.get("/map/tile/{z}/{x}/{y}")
def map_tile(z: int, x: int, y: int, fqn: str, bands: str = "", stretch: str = "percent",
             clip: float = 2.0, sd: float = 2.0):
    """One 256 x 256 map tile of an ArcGIS image (Web Mercator z/x/y, as the basemaps).
    Tiles load in parallel, are cached here and in the browser, so panning and zooming are fast."""
    if stretch not in STRETCH:
        raise HTTPException(400, f"stretch is one of {', '.join(STRETCH)}")
    info = map_info(fqn)
    if info.get("service") not in ("image", "map"):
        raise HTTPException(409, "Tiles are for ArcGIS images; PostGIS images use /map/image.")
    size = 2 * HALF / (1 << z)
    x1, y2 = -HALF + x * size, HALF - y * size
    x2, y1 = x1 + size, y2 - size
    e = info.get("extent")
    if e:                                            # outside the image: nothing to ask GeoHub for
        lon = lambda v: v / R_EARTH * 180 / math.pi
        lat = lambda v: math.degrees(2 * math.atan(math.exp(v / R_EARTH)) - math.pi / 2)
        if lon(x2) < e[0] or lon(x1) > e[2] or lat(y2) < e[1] or lat(y1) > e[3]:
            return Response(_EMPTY_PNG, media_type="image/png", headers={"Cache-Control": "public, max-age=86400"})
    key = (fqn, z, x, y, bands, stretch, clip, sd)
    hit = _TILES.pop(key, None)
    if hit is None:
        t = _table(fqn)
        if info["service"] == "map" and info.get("tiled"):
            src, tok, item, url = _arcgis(t)
            base = re.sub(r"/MapServer/\d+$", "/MapServer", url)
            try:
                r = _S.get(f"{base}/tile/{z}/{y}/{x}", params={"token": tok},
                           headers=arcgis_sources.headers(src), timeout=60)
            except requests.RequestException as ex:
                raise HTTPException(504, f"Cannot reach {src.label} ({type(ex).__name__}).")
            media = (r.headers.get("Content-Type") or "").split(";")[0]
            hit = (media, r.content) if r.status_code == 200 and media.startswith("image/") \
                else ("image/png", _EMPTY_PNG)
        else:
            hit = _arcgis_picture(info, t, bands, stretch, 0, f"{x1},{y1},{x2},{y2}", 256, 256, clip, sd, "png32")
    _TILES[key] = hit
    if len(_TILES) > MAX_TILES:
        _TILES.pop(next(iter(_TILES)))
    return Response(hit[1], media_type=hit[0], headers={"Cache-Control": "private, max-age=3600"})


def _pg_png(t, fqn, b, stretch, clip, sd):
    """The chosen bands of a PostGIS raster: (image bytes, media type, bounds, quality).
    The first time, a quick small preview is answered at once while the full-detail image is read
    in the background; the map asks again and swaps it in when it is ready ("preview" -> "full")."""
    name = t["name"]
    quality = "full"
    hit = raster_preview.cached(fqn)          # checked < 60 s ago: no database needed
    if hit is None:
        A, conn, schema = _pg(fqn)
        try:
            cur = conn.cursor()
            cur.execute("SET statement_timeout = 900000")
            for setting in ("SET postgis.gdal_enabled_drivers = 'ENABLE_ALL'", "SET postgis.enable_outdb_rasters = true"):
                try:
                    cur.execute(setting)
                except Exception:
                    conn.rollback()
                    cur = conn.cursor()
            rast = next(c for c, u in _pg_columns(cur, schema, name) if u == "raster")
            log = lambda m: print(m, flush=True)
            if raster_preview.peek(fqn) is not None:          # full image already made: check it
                hit = raster_preview.load(fqn, conn, schema, name, rast, log=log)
            else:                                             # first time: quick preview now,
                raster_preview.warm(fqn, lambda: A.pg_connect(fqn), schema, name, rast, log=log)
                hit = raster_preview.load(fqn, conn, schema, name, rast, log=log, px=raster_preview.QUICK_PX)
                quality = "preview"                           # full detail in the background
        except HTTPException:
            raise
        except Exception as e:
            import traceback
            traceback.print_exc()
            raise HTTPException(500, f"The image could not be drawn from PostGIS: {type(e).__name__}: {e}")
        finally:
            conn.close()
    t0 = time.time()
    img, media, ranges = raster_preview.render(hit, b, stretch, clip, sd)
    print(f"[map] {name}: bands {b}, {stretch} stretch ({quality}) "
          + ", ".join(f"{lo:.4g}..{hi:.4g}" for lo, hi in ranges)
          + f" ({time.time() - t0:.2f}s, {len(img) // 1024} KB)", flush=True)
    return img, media, hit["bounds"], quality
