"""Features.
Moved from map_routes.py."""
import json
import raster_preview
import time
from fastapi import HTTPException, Query, Request
from fastapi.responses import Response
from map_routes import MAX_FEATURES, arcgis_sources, router
from map_routes_layers import _arcgis, _get, _pg, _pg_columns, _table

LATE = ()

# The names this section defines; map_routes re-exports them (map_routes.<name> works).
__all__ = (
    '_FEAT', 'FEAT_TTL', '_REFRESHING', '_send_json', '_feat_path', '_feat_get', '_feat_put',
    '_arcgis_fc', '_refresh_later', 'map_features',
)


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
            import arcgis_pages
            page = arcgis_pages.page_size(fl.result(), 2000)
        except HTTPException:
            page = 1000
    page = max(100, min(page, 2000))
    want = min(limit, total) if total is not None else limit

    # a page ArcGIS cannot answer is split until it works; lines and polygons are generalised
    # for the screen (arcgis_pages.py), so large layers such as hydrology still draw
    import arcgis_pages
    pager = arcgis_pages.Pager(lambda p: _get(f"{lurl}/query", src, tok, **p),
                               {**base, "geometryPrecision": 6}, arcgis_pages.MAP_SIMPLIFY)
    if total is None:                          # count unknown: page one after the other
        feats = pager.until_short(0, want, page)
    else:                                      # pages in parallel (6 at a time)
        feats = pager.all(0, want, page, workers=6)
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
