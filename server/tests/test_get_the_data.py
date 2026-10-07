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
    monkeypatch.setattr(access_api, "om_table", lambda fqn: TABLE)
    row = {"fqn": FQN, "restricted": False}
    monkeypatch.setattr(public_api, "find", lambda fqn: row)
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
    monkeypatch.setattr(access_api, "find_token", lambda t: ({}, {"dataset": FQN if t == "good" else "other.table"}))
    monkeypatch.setattr(access_api, "log_use", lambda db, req, path, n: logged.append((path, n)))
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
    monkeypatch.setattr(access_api, "find_token", lambda t: ({}, {
        "id": "r1", "email": "aline@example.org", "usageType": "NON_COMMERCIAL", "purposes": ["ACADEMIA"],
        "dataset": FQN if t == "good" else "other.table"}))
    monkeypatch.setattr(access_api, "log_use", lambda db, req, path, n: logged.append((path, n)))
    TABLE["extension"] = {"agolItemId": "abc123", "license": "CC BY 4.0"}
    try:
        assert acc.get(f"/data/{FQN}/download.zip", params={"token": "bad"}).status_code == 403
        monkeypatch.setattr(access_api, "_agol_features", lambda item, limit: (
            json.load(gzip.open(Path(os.environ["MAP_DATA_DIR"]) / "health_facilities.geojson.gz", "rt"))["features"], 12))
        r = acc.get(f"/data/{FQN}/download.zip", params={"token": "good"})
    finally:
        TABLE["extension"] = {}
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/zip"
    assert 'filename="health_facilities.zip"' in r.headers["content-disposition"]
    files = _zip(r)
    assert set(files) == {"health_facilities.geojson", "health_facilities_metadata.json", "health_facilities_metadata.csv", "README.txt"}
    assert len(json.loads(files["health_facilities.geojson"])["features"]) == 12
    meta = json.loads(files["health_facilities_metadata.json"])
    assert meta["identifier"] == FQN and meta["distribution"]["format"] == "GeoJSON"
    assert meta["distribution"]["records"] == 12 and meta["distribution"]["complete"] is True
    assert meta["properties"] == {"license": "CC BY 4.0"}          # internal agolItemId left out
    assert meta["download"]["downloadedBy"] == "aline@example.org"
    assert [c["name"] for c in meta["columns"]][:4] == ["id", "name", "level", "geom"]
    assert meta["spatial"]["geometryTypes"] == {"Point": 12}
    rows = files["health_facilities_metadata.csv"].lstrip("\ufeff").splitlines()
    assert rows[0].startswith("section,field,value") and any(r.startswith("column,level,") for r in rows)
    readme = files["README.txt"]
    assert "HEALTH_FACILITIES" in readme or "HEALTH FACILITIES" in readme.upper()
    assert "COLUMNS (DATA DICTIONARY)" in readme and "geopandas" in readme and "CC BY 4.0" in readme
    assert logged == [(f"/data/{FQN}/download.zip", 12)]


def test_zip_download_table_is_csv(apps):
    _, acc, _, access_api, monkeypatch = apps
    table = {"name": "population", "fullyQualifiedName": "x.population", "extension": {},
             "columns": [{"name": "district", "dataType": "VARCHAR"}, {"name": "population", "dataType": "INT"}]}
    monkeypatch.setattr(access_api, "om_table", lambda fqn: table)
    monkeypatch.setattr(access_api, "find_token", lambda t: ({}, {"id": "r2", "email": "a@b.c", "dataset": "x.population"}))
    monkeypatch.setattr(access_api, "log_use", lambda *a: None)
    monkeypatch.setattr(access_api, "fetch", lambda fqn, limit, offset: (["district", "population"],
                                                                         [["Huye", 381900], ["Gasabo", 879505]], 2))
    files = _zip(acc.get("/data/x.population/download.zip", params={"token": "t"}))
    assert set(files) == {"population.csv", "population_metadata.json", "population_metadata.csv", "README.txt"}
    assert "min 381900, max 879505" in files["README.txt"]
    assert files["population.csv"].lstrip("﻿").splitlines()[1] == "Huye,381900"
    assert json.loads(files["population_metadata.json"])["distribution"]["format"] == "CSV"


def test_zip_falls_back_to_csv_without_geometry_on_server(apps, tmp_path, monkeypatch):
    _, acc, _, access_api, _ = apps
    monkeypatch.setenv("MAP_DATA_DIR", str(tmp_path / "empty"))
    monkeypatch.setenv("PG_ENABLED", "0")
    monkeypatch.setattr(access_api, "find_token", lambda t: ({}, {"id": "r3", "email": "a@b.c", "dataset": FQN}))
    monkeypatch.setattr(access_api, "log_use", lambda *a: None)
    monkeypatch.setattr(access_api, "fetch", lambda fqn, limit, offset: (["id", "name"], [[1, "HC 1"]], 1))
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
    monkeypatch.setattr(public_api, "_om", lambda path, params=None: table)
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
