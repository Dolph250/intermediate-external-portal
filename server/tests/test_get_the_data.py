"""Tests for the "Get the data" endpoints (map layer and GeoJSON download), no database needed.

    cd server && pip install fastapi uvicorn psycopg2-binary requests pytest httpx && pytest -q
"""
import gzip
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tests.patching import patch_access  # noqa: E402
from patching import patch_everywhere  # noqa: E402
os.environ.setdefault("PUBLIC_AUTH_SECRET", "test-secret")

FQN = "rsa_gisdb.gisdb.public.health_facilities"
TABLE = {
    "name": "health_facilities",
    "fullyQualifiedName": FQN,
    "columns": [{"name": "id", "dataType": "INT"}, {"name": "name", "dataType": "VARCHAR"},
                {"name": "level", "dataType": "VARCHAR"}, {"name": "geom", "dataType": "GEOMETRY"}],
    "extension": {},
}


@pytest.fixture()
def apps(tmp_path, monkeypatch):
    feats = [{"type": "Feature", "geometry": {"type": "Point", "coordinates": [30.0612345678, -1.9441234567]},
              "properties": {"id": i, "name": f"HC {i}", "level": "Health centre", "beds": 10}} for i in range(12)]
    with gzip.open(tmp_path / "health_facilities.geojson.gz", "wt", encoding="utf-8") as fh:
        json.dump({"type": "FeatureCollection", "features": feats}, fh)
    monkeypatch.setenv("MAP_DATA_DIR", str(tmp_path))

    import access_api
    import public_api
    from fastapi.testclient import TestClient

    access_api._geo_cache.clear()
    patch_access(monkeypatch, "om_table", lambda fqn: TABLE)
    row = {"fqn": FQN, "restricted": False}
    patch_everywhere(monkeypatch, public_api, "find", lambda fqn, *a, **k: row)
    patch_everywhere(monkeypatch, public_api, "REQUIRE_APPROVAL", False)   # these tests are about data, not visibility
    patch_access(monkeypatch, "COLUMN_RULE", "off")        # (untagged sample columns)
    return TestClient(public_api.app), TestClient(access_api.app), row, access_api, monkeypatch


def test_map_layer(apps):
    pub, _, row, _, _ = apps
    r = pub.get(f"/datasets/{FQN}/map", params={"limit": 5})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 12 and body["truncated"] is True and len(body["features"]) == 5
    assert body["fields"] == ["id", "name", "level"]          # geometry column left out
    f = body["features"][0]
    assert f["geometry"]["coordinates"] == [30.06123, -1.94412]  # rounded to ~1 m
    assert set(f["properties"]) == {"id", "name", "level"}      # pop-up fields only, not "beds"


def test_map_hidden_for_restricted(apps):
    pub, _, row, _, _ = apps
    row["restricted"] = True
    assert pub.get(f"/datasets/{FQN}/map").status_code == 403


def test_geojson_download_needs_matching_token(apps):
    _, acc, _, access_api, monkeypatch = apps
    logged = []
    patch_access(monkeypatch, "find_token", lambda t: ({}, {"dataset": FQN if t == "good" else "other.table"}))
    patch_access(monkeypatch, "log_use", lambda db, req, path, n: logged.append((path, n)))
    assert acc.get(f"/data/{FQN}/download.geojson", params={"token": "bad"}).status_code == 403
    r = acc.get(f"/data/{FQN}/download.geojson", params={"token": "good"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/geo+json")
    assert 'filename="health_facilities.geojson"' in r.headers["content-disposition"]
    fc = r.json()
    assert len(fc["features"]) == 12 and fc["features"][0]["properties"]["beds"] == 10  # full attributes
    assert logged == [(f"/data/{FQN}/download.geojson", 12)]


def _zip(resp):
    import io
    import zipfile
    z = zipfile.ZipFile(io.BytesIO(resp.content))
    return {n: z.read(n).decode("utf-8") for n in z.namelist()}


def test_zip_download_spatial_layer(apps):
    _, acc, _, access_api, monkeypatch = apps
    logged = []
    patch_access(monkeypatch, "find_token", lambda t: ({}, {
        "id": "r1", "email": "aline@example.org", "usageType": "NON_COMMERCIAL", "purposes": ["ACADEMIA"],
        "dataset": FQN if t == "good" else "other.table"}))
    patch_access(monkeypatch, "log_use", lambda db, req, path, n: logged.append((path, n)))
    TABLE["extension"] = {"agolItemId": "abc123", "license": "internal note", "agolTermsOfUse": "CC BY 4.0"}
    try:
        assert acc.get(f"/data/{FQN}/download.zip", params={"token": "bad"}).status_code == 403
        patch_access(monkeypatch, "_agol_features", lambda item, limit: (
            json.load(gzip.open(Path(os.environ["MAP_DATA_DIR"]) / "health_facilities.geojson.gz", "rt"))["features"], 12))
        r = acc.get(f"/data/{FQN}/download.zip", params={"token": "good"})
    finally:
        TABLE["extension"] = {}
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/zip"
    assert 'filename="health_facilities.zip"' in r.headers["content-disposition"]
    files = _zip(r)
    assert set(files) == {"health_facilities.geojson", "health_facilities_metadata.json", "health_facilities_metadata.txt", "health_facilities_attributes.csv", "README.md"}
    assert len(json.loads(files["health_facilities.geojson"])["features"]) == 12
    meta = json.loads(files["health_facilities_metadata.json"])
    assert "identifier" not in meta and "source" not in meta and meta["distribution"]["format"] == "GeoJSON"
    assert meta["distribution"]["records"] == 12 and meta["distribution"]["complete"] is True
    assert meta["properties"] == {"Terms Of Use": "CC BY 4.0"}   # display name; agolItemId and licence stay out
    assert meta["download"]["downloadedBy"] == "aline@example.org"
    assert [c["name"] for c in meta["columns"]][:4] == ["id", "name", "level", "geom"]
    assert meta["spatial"]["geometryTypes"] == {"Point": 12}
    readme = files["README.md"]
    assert readme.startswith("# health_facilities")
    assert "## Columns (data dictionary)" in readme and "| 3 | `level` |" in readme
    assert "geopandas" in readme and "CC BY 4.0" in readme
    assert logged == [(f"/data/{FQN}/download.zip", 12)]


def test_zip_download_table_is_csv(apps):
    _, acc, _, access_api, monkeypatch = apps
    table = {"name": "population", "fullyQualifiedName": "x.population", "extension": {},
             "columns": [{"name": "district", "dataType": "VARCHAR"}, {"name": "population", "dataType": "INT"}]}
    patch_access(monkeypatch, "om_table", lambda fqn: table)
    patch_access(monkeypatch, "find_token", lambda t: ({}, {"id": "r2", "email": "a@b.c", "dataset": "x.population"}))
    patch_access(monkeypatch, "log_use", lambda *a: None)
    patch_access(monkeypatch, "fetch", lambda fqn, limit, offset: (["district", "population"],
                                                                         [["Huye", 381900], ["Gasabo", 879505]], 2))
    files = _zip(acc.get("/data/x.population/download.zip", params={"token": "t"}))
    assert set(files) == {"population.csv", "population_metadata.json", "population_metadata.txt", "population_attributes.csv", "README.md"}
    assert "min 381900, max 879505" in files["README.md"]
    assert files["population.csv"].lstrip("﻿").splitlines()[1] == "Huye,381900"
    assert json.loads(files["population_metadata.json"])["distribution"]["format"] == "CSV"


def test_zip_falls_back_to_csv_without_geometry_on_server(apps, tmp_path, monkeypatch):
    _, acc, _, access_api, _ = apps
    monkeypatch.setenv("MAP_DATA_DIR", str(tmp_path / "empty"))
    monkeypatch.setenv("PG_ENABLED", "0")
    patch_access(monkeypatch, "find_token", lambda t: ({}, {"id": "r3", "email": "a@b.c", "dataset": FQN}))
    patch_access(monkeypatch, "log_use", lambda *a: None)
    patch_access(monkeypatch, "fetch", lambda fqn, limit, offset: (["id", "name"], [[1, "HC 1"]], 1))
    files = _zip(acc.get(f"/data/{FQN}/download.zip", params={"token": "t"}))
    assert "health_facilities.csv" in files
    assert "Geometry was not available" in json.loads(files["health_facilities_metadata.json"])["distribution"]["note"]


def _table(n_cols, sample_rows=0, row_count=None):
    cols = [{"name": f"c{i}", "dataType": "VARCHAR"} for i in range(1, n_cols + 1)] + [{"name": "geom", "dataType": "GEOMETRY"}]
    names = [c["name"] for c in cols]
    t = {"columns": cols, "sampleData": {"columns": names, "rows": [[f"{c}-{r}" for c in names] for r in range(sample_rows)]}}
    if row_count is not None:
        t["profile"] = {"rowCount": row_count}
    return t


def _rows(n_cols, n_rows):
    return lambda fqn, limit, offset: ([f"c{i}" for i in range(1, n_cols + 1)],
                                       [[f"v{i}-{r}" for i in range(1, n_cols + 1)] for r in range(min(limit, n_rows))], n_rows)


def _preview(apps, table, fetch):
    pub, _, _, _, monkeypatch = apps
    import public_api
    patch_everywhere(monkeypatch, public_api, "_om", lambda path, params=None: table)
    monkeypatch.setattr(public_api.access, "fetch", fetch)
    return pub.get(f"/datasets/{FQN}/sample").json()


def _broken(*a):
    raise RuntimeError("no database")


def test_preview_big_dataset_shows_10_rows(apps):
    s = _preview(apps, _table(4), _rows(4, 31))
    assert s["source"] == "dataset" and s["big"] is True and s["totalRows"] == 31
    assert len(s["rows"]) == 10 and s["columns"] == ["c1", "c2", "c3", "c4"]        # every column, no geometry


def test_preview_small_dataset_shows_5_rows(apps):
    s = _preview(apps, _table(14), _rows(14, 30))
    assert s["big"] is False and len(s["rows"]) == 5 and len(s["columns"]) == 14


def test_preview_tiny_dataset_shows_every_row(apps):
    s = _preview(apps, _table(3), _rows(3, 3))
    assert len(s["rows"]) == 3 and s["totalRows"] == 3


def test_preview_falls_back_to_stored_sample_with_row_count(apps):
    s = _preview(apps, _table(5, sample_rows=50, row_count=1200), _broken)
    assert s["source"] == "catalogue sample" and len(s["rows"]) == 10 and s["totalRows"] == 1200
    s = _preview(apps, _table(5, sample_rows=12), _broken)                        # no row count: 12 known rows
    assert len(s["rows"]) == 5


def test_preview_with_no_rows_lists_the_columns(apps):
    s = _preview(apps, _table(7), _broken)
    assert s["rows"] == [] and len(s["columns"]) == 7


# ------------------------------------------------------------------ format picker downloads
def _zip_bytes(resp):
    import io
    import zipfile
    z = zipfile.ZipFile(io.BytesIO(resp.content))
    return {n: z.read(n) for n in z.namelist()}


def _signed_in(access_api, monkeypatch, fqn=FQN):
    patch_access(monkeypatch, "find_token", lambda t: ({}, {"id": "r9", "email": "a@b.c", "dataset": fqn}))
    patch_access(monkeypatch, "log_use", lambda *a: None)


def test_formats_offered_for_a_map_layer(apps):
    _, acc, _, access_api, monkeypatch = apps
    _signed_in(access_api, monkeypatch)
    r = acc.get(f"/data/{FQN}/formats", params={"token": "t"}).json()
    assert r["kind"] == "vector" and r["native"] == "geojson"
    assert [f["id"] for f in r["formats"] if f["available"]] == ["geojson", "shapefile", "csv", "kml", "gpkg"]
    assert r["formats"][0]["native"] is True
    tif = next(f for f in r["formats"] if f["id"] == "geotiff")
    assert tif["available"] is False and "map layer" in tif["reason"]


@pytest.mark.parametrize("fmt,data_files", [
    ("geojson", {"health_facilities.geojson"}),
    ("shapefile", {"health_facilities.shp", "health_facilities.shx", "health_facilities.dbf",
                   "health_facilities.prj", "health_facilities.cpg"}),
    ("gpkg", {"health_facilities.gpkg"}),
    ("kml", {"health_facilities.kml", "health_facilities.kmz"}),
    ("csv", {"health_facilities.csv"}),
])
def test_download_map_layer_in_each_format(apps, fmt, data_files):
    _, acc, _, access_api, monkeypatch = apps
    _signed_in(access_api, monkeypatch)
    r = acc.get(f"/data/{FQN}/download/{fmt}", params={"token": "t"})
    assert r.status_code == 200, r.text
    assert f'filename="health_facilities_{fmt}.zip"' in r.headers["content-disposition"]
    files = _zip_bytes(r)
    assert set(files) == data_files | {"health_facilities_metadata.json", "health_facilities_metadata.txt", "health_facilities_attributes.csv", "README.md"}
    meta = json.loads(files["health_facilities_metadata.json"])
    assert meta["distribution"]["records"] == 12
    assert meta["distribution"]["format"] == {"geojson": "GeoJSON", "shapefile": "Shapefile", "gpkg": "GeoPackage",
                                              "kml": "KML / KMZ", "csv": "CSV"}[fmt]
    if fmt == "csv":
        lines = files["health_facilities.csv"].decode("utf-8").lstrip("﻿").splitlines()
        assert lines[0] == "id,name,level,beds,longitude,latitude,geometry_wkt"
        assert lines[1].endswith("POINT (30.0612345678 -1.9441234567)")


def test_gpkg_shapefile_kml_open_in_gdal(apps, tmp_path):
    pyogrio = pytest.importorskip("pyogrio")
    _, acc, _, access_api, monkeypatch = apps
    _signed_in(access_api, monkeypatch)
    for fmt, main in (("gpkg", "health_facilities.gpkg"), ("shapefile", "health_facilities.shp"),
                      ("kml", "health_facilities.kml")):
        out = tmp_path / fmt
        out.mkdir()
        for n, b in _zip_bytes(acc.get(f"/data/{FQN}/download/{fmt}", params={"token": "t"})).items():
            (out / n).write_bytes(b)
        info = pyogrio.read_info(out / main)
        assert info["features"] == 12, fmt
        if fmt != "kml":                       # GDAL's KML driver reports layers as "Unknown" type
            assert info["geometry_type"] == "Point", fmt
            assert "4326" in str(info["crs"]), fmt


def test_gpkg_mixed_polygons_become_multipolygon(tmp_path):
    pyogrio = pytest.importorskip("pyogrio")
    import dataset_package
    sq = [[[30, -2], [30.1, -2], [30.1, -1.9], [30, -1.9], [30, -2]]]
    feats = [{"type": "Feature", "geometry": {"type": "Polygon", "coordinates": sq}, "properties": {"a": 1}},
             {"type": "Feature", "geometry": {"type": "MultiPolygon", "coordinates": [sq]}, "properties": {"a": 2}},
             {"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[30, -2], [30.2, -2.1]]},
              "properties": {"a": 3}}]
    f = tmp_path / "x.gpkg"
    f.write_bytes(dataset_package.to_gpkg(feats, "x"))
    layers = {name: gtype for name, gtype in pyogrio.list_layers(f)}
    assert layers == {"x_polygons": "MultiPolygon", "x_lines": "LineString"}


def test_table_formats_and_refusals(apps):
    _, acc, _, access_api, monkeypatch = apps
    table = {"name": "population", "fullyQualifiedName": "x.population", "extension": {},
             "columns": [{"name": "district", "dataType": "VARCHAR"}, {"name": "population", "dataType": "INT"}]}
    patch_access(monkeypatch, "om_table", lambda fqn: table)
    _signed_in(access_api, monkeypatch, "x.population")
    patch_access(monkeypatch, "fetch", lambda fqn, limit, offset: (["district", "population"],
                                                                         [["Huye", 381900], ["Gasabo", 879505]], 2))
    menu = acc.get("/data/x.population/formats", params={"token": "t"}).json()["formats"]
    assert [f["id"] for f in menu if f["available"]] == ["csv", "xlsx", "json"]
    files = _zip_bytes(acc.get("/data/x.population/download/json", params={"token": "t"}))
    assert json.loads(files["population.json"]) == [{"district": "Huye", "population": 381900},
                                                    {"district": "Gasabo", "population": 879505}]
    r = acc.get("/data/x.population/download/shapefile", params={"token": "t"})
    assert r.status_code == 409 and "format conflict" in r.json()["detail"]
    assert acc.get("/data/x.population/download/dwg", params={"token": "t"}).status_code == 400


def test_raster_download_and_map_preview(apps, tmp_path, monkeypatch):
    rasterio = pytest.importorskip("rasterio")
    import numpy as np
    from rasterio.transform import from_origin
    _, acc, _, access_api, _ = apps
    tif = tmp_path / "ndvi_2024.tif"
    with rasterio.open(tif, "w", driver="GTiff", width=300, height=200, count=1, dtype="float32",
                       crs="EPSG:32735", transform=from_origin(780000, 9800000, 30, 30)) as dst:
        dst.write(np.random.rand(1, 200, 300).astype("float32"))
    table = {"name": "ndvi_2024", "fullyQualifiedName": "x.ndvi_2024", "extension": {"filePath": str(tif)},
             "tags": [{"tagFQN": "DataType.Raster"}], "columns": [{"name": "rast", "dataType": "UNKNOWN"}]}
    patch_access(monkeypatch, "om_table", lambda fqn: table)
    _signed_in(access_api, monkeypatch, "x.ndvi_2024")
    assert acc.get("/data/x.ndvi_2024/formats", params={"token": "t"}).json()["kind"] == "raster"
    files = _zip_bytes(acc.get("/data/x.ndvi_2024/download/geotiff", params={"token": "t"}))
    assert files["ndvi_2024.tif"] == tif.read_bytes()
    assert "rasterio" in files["README.md"].decode()
    assert set(files) == {"ndvi_2024.tif", "ndvi_2024_metadata.json", "ndvi_2024_metadata.txt", "ndvi_2024_attributes.csv", "README.md"}

    import public_api
    from fastapi.testclient import TestClient
    patch_everywhere(monkeypatch, public_api, "find", lambda fqn, *a, **k: {"fqn": "x.ndvi_2024", "restricted": False})
    monkeypatch.setenv("RASTER_PREVIEW_MAX_PX", "100")
    import data_package
    patch_everywhere(monkeypatch, data_package, "PREVIEW_MAX_PX", 100)
    public_api._raster_cache.clear()
    r = TestClient(public_api.app).get("/datasets/x.ndvi_2024/raster")
    assert r.status_code == 200 and r.headers["content-type"] == "image/tiff"
    with rasterio.MemoryFile(r.content) as mem, mem.open() as src:
        assert max(src.width, src.height) == 100 and src.crs.to_epsg() == 4326   # warped to WGS 84 for the map


def test_native_format_from_catalogue_property(apps):
    import dataset_package
    t = dict(TABLE, extension={"format": "SHP"})
    assert dataset_package.native_format(t) == "shapefile"
    assert dataset_package.format_menu(t)[0]["id"] == "shapefile"
    raster = {"name": "dem", "tags": [{"tagFQN": "DataType.Raster"}], "columns": [], "extension": {"format": "csv"}}
    assert dataset_package.native_format(raster) == "geotiff"          # a wrong property is ignored
    menu = dataset_package.format_menu(raster)
    assert [f["id"] for f in menu if f["available"]] == ["geotiff"]
    assert "only be delivered as GeoTIFF" in next(f for f in menu if f["id"] == "shapefile")["reason"]


def test_vector_refuses_table_only_formats(apps):
    _, acc, _, access_api, monkeypatch = apps
    _signed_in(access_api, monkeypatch)
    for fmt in ("xlsx", "json", "geotiff"):
        r = acc.get(f"/data/{FQN}/download/{fmt}", params={"token": "t"})
        assert r.status_code == 409 and "format conflict" in r.json()["detail"], fmt


def test_kmz_holds_doc_kml(apps):
    import io, zipfile
    _, acc, _, access_api, monkeypatch = apps
    _signed_in(access_api, monkeypatch)
    files = _zip_bytes(acc.get(f"/data/{FQN}/download/kml", params={"token": "t"}))
    kmz = zipfile.ZipFile(io.BytesIO(files["health_facilities.kmz"]))
    assert kmz.namelist() == ["doc.kml"] and kmz.read("doc.kml") == files["health_facilities.kml"]
