"""Info.
Moved from map_routes.py."""
import json
import raster_preview
import re
import time
from fastapi import HTTPException
from map_routes import INFO_TTL, _INFO, arcgis_sources, router
from map_routes_layers import (
    _arcgis,
    _default_rgb,
    _get,
    _image_service_info,
    _is_raster,
    _item_box,
    _pg,
    _pg_columns,
    _presets,
    _sentinel_names,
    _table,
)

LATE = ()

# The names this section defines; map_routes re-exports them (map_routes.<name> works).
__all__ = (
    'map_info', '_pg_raster_info',
)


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
