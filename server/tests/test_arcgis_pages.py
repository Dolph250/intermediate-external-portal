"""Large ArcGIS layers: a failing page is split, Esri JSON is the fallback, one bad feature is skipped."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from fastapi import HTTPException  # noqa: E402
import arcgis_pages as A  # noqa: E402

N = 37
BAD = 20            # this feature fails as GeoJSON but works as Esri JSON
WORST = 31          # this one fails in both formats


def fake_get(p):
    o, n, f = p["resultOffset"], p["resultRecordCount"], p["f"]
    ids = list(range(o, min(o + n, N)))
    if n > 8 or (WORST in ids) or (f == "geojson" and BAD in ids):
        raise HTTPException(502, "RSA GeoHub (ArcGIS Enterprise): Unable to complete operation.")
    if f == "geojson":
        return {"features": [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [i, 0]},
                              "properties": {"id": i}} for i in ids]}
    return {"features": [{"geometry": {"rings": [[[0, 0], [0, 1], [1, 1], [1, 0], [0, 0]]]}, "attributes": {"id": i}} for i in ids]}


def test_split_fallback_and_skip():
    pg = A.Pager(fake_get, {"where": "1=1"}, simplify=0.0001)
    feats = pg.all(0, N, 16)
    ids = [f["properties"]["id"] for f in feats]
    assert ids == [i for i in range(N) if i != WORST]
    assert pg.skipped == 1
    assert next(f for f in feats if f["properties"]["id"] == BAD)["geometry"]["type"] == "Polygon"


def test_other_errors_are_not_hidden():
    def denied(p):
        raise HTTPException(403, "no")
    try:
        A.Pager(denied, {}).all(0, 10, 5)
    except HTTPException as e:
        assert e.status_code == 403
    else:
        raise AssertionError("403 swallowed")


def test_esri_shapes():
    assert A.esri_to_geojson({"paths": [[[0, 0], [1, 1]]]})["type"] == "LineString"
    two = A.esri_to_geojson({"rings": [[[0, 0], [0, 2], [2, 2], [2, 0], [0, 0]], [[0.5, 0.5], [1, 0.5], [1, 1], [0.5, 1], [0.5, 0.5]]]})
    assert two["type"] == "Polygon" and len(two["coordinates"]) == 2           # outer ring + hole
    assert A.page_size({"maxRecordCount": 2000, "geometryType": "esriGeometryPolyline"}) == 500
