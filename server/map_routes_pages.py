"""Features, page by page.
Moved from map_routes.py."""
import json
import math
import raster_preview
import re
import requests
import time
from fastapi import HTTPException, Query, Request
from fastapi.responses import Response
from map_routes import arcgis_sources, router
from map_routes_layers import MAX_TILES, _S, _TILES, _arcgis, _get, _pg, _pg_columns, _table
from map_routes_info import map_info
from map_routes_features import FEAT_TTL, _feat_get, _feat_put, _refresh_later, _send_json

LATE = ()

# The names this section defines; map_routes re-exports them (map_routes.<name> works).
__all__ = (
    '_ALAYER', '_arcgis_meta', '_arcgis_page', 'map_features_page', 'STRETCH', '_bands_arg',
    'map_image', '_arcgis_picture', '_EMPTY_PNG', 'R_EARTH', 'HALF', 'map_tile', '_pg_png',
)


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
            import arcgis_pages
            page = arcgis_pages.page_size(fl.result(), 2000)
        except HTTPException:
            page = 1000
    page = max(100, min(page, 2000))
    _ALAYER[fqn] = (time.time(), lurl, page, total)
    return lurl, page, total


def _arcgis_page(fqn, t, a, offset, limit):
    import gzip
    t0 = time.time()
    src, tok, item, url = a
    lurl, page, total = _arcgis_meta(fqn, t, a, refresh=(offset == 0))
    import arcgis_pages
    pager = arcgis_pages.Pager(lambda p: _get(f"{lurl}/query", src, tok, **p),
                               {"where": "1=1", "outFields": "*", "outSR": 4326, "returnGeometry": "true",
                                "geometryPrecision": 6}, arcgis_pages.MAP_SIMPLIFY)
    end = offset + limit if total is None else min(offset + limit, total)
    if total is None:
        feats = pager.until_short(offset, end - offset, page)
        nxt = offset + len(feats) if len(feats) >= limit else None
    else:
        feats = pager.all(offset, end, page, workers=6)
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
