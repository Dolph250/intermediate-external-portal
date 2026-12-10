"""The map in pages: every feature, only the columns the public may see, pages cached."""
import gzip
import json
import os
import sys
import types
from patching import patch_everywhere  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

TABLE = {"name": "power_lv_rw", "fullyQualifiedName": "rsa_gisdb.gisdb.public.power_lv_rw",
         "columns": [{"name": "ogc_fid", "dataType": "INT"}, {"name": "voltage", "dataType": "VARCHAR"},
                     {"name": "phone", "dataType": "VARCHAR"}, {"name": "geom", "dataType": "GEOMETRY"}]}


def make(monkeypatch, pages):
    import public_api
    from fastapi.testclient import TestClient
    from fastapi.responses import Response
    row = {"fqn": TABLE["fullyQualifiedName"], "restricted": False}
    patch_everywhere(monkeypatch, public_api, "find", lambda fqn, *a, **k: row)
    patch_everywhere(monkeypatch, public_api, "_guard", lambda r, t: None)
    monkeypatch.setattr(public_api.access, "om_table", lambda fqn: TABLE)
    monkeypatch.setattr(public_api.access, "hidden_columns", lambda t: {"phone"})
    patch_everywhere(monkeypatch, public_api.access.dataset_package, "is_raster", lambda t: False)
    calls = []

    def page(request, fqn, after="", limit=10000):
        calls.append(after)
        body = pages[after]
        return Response(gzip.compress(json.dumps(body).encode()), media_type="application/json",
                        headers={"Content-Encoding": "gzip"})
    monkeypatch.setitem(sys.modules, "map_routes", types.SimpleNamespace(map_features_page=page))
    public_api._page_cache.clear()
    return TestClient(public_api.app), calls


def feat(i):
    return {"type": "Feature", "geometry": {"type": "Point", "coordinates": [30, -2]},
            "properties": {"ogc_fid": i, "voltage": "LV", "phone": "0788"}}


def test_pages_until_the_last_and_private_columns_left_out(monkeypatch):
    client, calls = make(monkeypatch, {
        "": {"features": [feat(1), feat(2)], "numberMatched": 3, "next": "(0,2)"},
        "(0,2)": {"features": [feat(3)], "numberMatched": None, "next": None}})
    a = client.get("/datasets/x/map/page", params={"limit": 2}).json()
    assert a["numberMatched"] == 3 and a["next"] == "(0,2)" and len(a["features"]) == 2
    assert set(a["features"][0]["properties"]) == {"ogc_fid", "voltage"}
    b = client.get("/datasets/x/map/page", params={"after": a["next"], "limit": 2}).json()
    assert b["next"] is None and b["features"][0]["properties"]["ogc_fid"] == 3
    client.get("/datasets/x/map/page", params={"limit": 2})            # second visit: from the cache
    assert calls == ["", "(0,2)"]
