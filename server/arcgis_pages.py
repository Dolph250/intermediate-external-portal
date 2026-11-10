"""
arcgis_pages.py - read the features of a large ArcGIS layer without the server giving up.

A big layer (for example the national hydrology layer: long rivers and lake outlines with many
thousand vertices each) makes ArcGIS answer "Unable to complete operation." or time out when it is
asked for a full page (1,000-2,000 features) in GeoJSON. Three things fix it here:

  1. A page that fails is split in two, and again, down to single features, so one heavy part of
     the layer never stops the rest. A single feature that still fails is skipped and counted.
  2. When ArcGIS cannot write GeoJSON for a request, the same request is asked in its own format
     (f=json, "Esri JSON") and turned into GeoJSON here.
  3. For the map (not for downloads) the geometry can be generalised by ArcGIS
     (maxAllowableOffset, in degrees): far fewer vertices, the same picture on screen.

Used by access_api.py (downloads, public map) and map_routes.py (internal map pages).
"""
import os
import threading

from fastapi import HTTPException

# the smallest request worth splitting further; below it a failing feature is skipped
MIN_SPLIT = 1
# map previews: ~11 m in degrees; 0 turns generalisation off
MAP_SIMPLIFY = float(os.environ.get("ARCGIS_MAP_SIMPLIFY", "0.0001"))
# page size used for heavy (line / polygon) layers, whatever the layer allows
HEAVY_PAGE = int(os.environ.get("ARCGIS_HEAVY_PAGE", "500"))
RETRYABLE = (502, 503, 504)


def page_size(info, default=1000):
    """The page size to ask for: the layer's maxRecordCount, smaller for lines and polygons."""
    try:
        page = int((info or {}).get("maxRecordCount") or default)
    except (TypeError, ValueError):
        page = default
    gtype = str((info or {}).get("geometryType") or "")
    if gtype in ("esriGeometryPolygon", "esriGeometryPolyline"):
        page = min(page, HEAVY_PAGE)
    return max(1, min(page, 2000))


# ------------------------------------------------------------ Esri JSON -> GeoJSON
def _ring_area(r):
    return sum((b[0] - a[0]) * (b[1] + a[1]) for a, b in zip(r, r[1:] + r[:1]))   # > 0: clockwise


def esri_to_geojson(g):
    """An Esri JSON geometry as a GeoJSON geometry (None when empty)."""
    if not g:
        return None
    if "x" in g and "y" in g:
        if g["x"] is None or g["y"] is None:
            return None
        return {"type": "Point", "coordinates": [g["x"], g["y"]]}
    if g.get("points"):
        return {"type": "MultiPoint", "coordinates": g["points"]}
    if g.get("paths"):
        paths = [p for p in g["paths"] if p]
        if len(paths) == 1:
            return {"type": "LineString", "coordinates": paths[0]}
        return {"type": "MultiLineString", "coordinates": paths}
    if g.get("rings"):
        polys = []
        for ring in g["rings"]:
            if len(ring) < 4:
                continue
            if _ring_area([tuple(p[:2]) for p in ring]) >= 0 or not polys:   # clockwise = outer ring
                polys.append([ring])
            else:                                                             # hole of the last outer ring
                polys[-1].append(ring)
        if not polys:
            return None
        if len(polys) == 1:
            return {"type": "Polygon", "coordinates": polys[0]}
        return {"type": "MultiPolygon", "coordinates": polys}
    return None


def esri_features(d):
    """Features of an f=json answer as GeoJSON features."""
    out = []
    for f in (d or {}).get("features") or []:
        out.append({"type": "Feature", "geometry": esri_to_geojson(f.get("geometry")),
                    "properties": f.get("attributes") or {}})
    return out


# ------------------------------------------------------------------ the reader
class Pager:
    """get(params) -> JSON dict for one /query request (raises HTTPException on an ArcGIS error).
    base: the query parameters shared by every page (where, outFields, outSR, ...)."""

    def __init__(self, get, base, simplify=0.0):
        self.get = get
        self.base = {k: v for k, v in base.items() if k != "f"}
        if simplify:
            self.base["maxAllowableOffset"] = simplify
        self.skipped = 0
        self._lock = threading.Lock()

    def _ask(self, offset, count, fmt):
        d = self.get({**self.base, "resultOffset": offset, "resultRecordCount": count, "f": fmt})
        return (d.get("features") or []) if fmt == "geojson" else esri_features(d)

    def range(self, offset, count):
        """Features [offset, offset + count): split on failure, Esri JSON as a fallback."""
        if count <= 0:
            return []
        try:
            return self._ask(offset, count, "geojson")
        except HTTPException as e:
            if e.status_code not in RETRYABLE:
                raise
            first = e
        if count > MIN_SPLIT:
            half = count // 2
            return self.range(offset, half) + self.range(offset + half, count - half)
        try:
            return self._ask(offset, count, "json")
        except HTTPException as e:
            if e.status_code not in RETRYABLE:
                raise
            with self._lock:
                self.skipped += count
            print(f"[arcgis] skipped feature {offset}: {first.detail}", flush=True)
            return []

    def all(self, start, end, page, workers=4):
        """Features [start, end) in pages of `page`, `workers` pages at a time."""
        from concurrent.futures import ThreadPoolExecutor
        offsets = list(range(start, end, page))
        feats = []
        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            for batch in pool.map(lambda o: self.range(o, min(page, end - o)), offsets):
                feats += batch
        return feats

    def until_short(self, start, want, page):
        """Count unknown: one page after the other until a short page."""
        feats = []
        while len(feats) < want:
            n = min(page, want - len(feats))
            batch = self.range(start + len(feats), n)
            feats += batch
            if len(batch) < n:
                break
        return feats
