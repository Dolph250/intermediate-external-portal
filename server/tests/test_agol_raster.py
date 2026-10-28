"""Images published on ArcGIS (GeoHub): GeoTIFF for downloads and the map preview."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("GEOHUB_ARCGIS_URL", "https://gh.example.rw/portal")
os.environ.setdefault("GEOHUB_ARCGIS_TOKEN", "TOK")
import pytest  # noqa: E402
import arcgis_sources  # noqa: E402
import data_package  # noqa: E402

TIFF = b"II*\x00" + b"\x00" * 60
BASE = "https://gh.example.rw"


class R:
    def __init__(self, js=None, content=b"", status=200):
        self._js, self.content, self.status_code = js, content, status
        self.headers = {"Content-Length": str(len(content))} if content else {}

    def json(self):
        if self._js is None:
            raise ValueError
        return self._js


def table(item="IMG", layer="0"):
    return {"name": "LST_07_2025_tif", "fullyQualifiedName": "RSA_GeoHub_Enterprise.geohub.layers.LST_07_2025_tif",
            "extension": {"agolItemId": item, "agolKind": "raster", "agolLayerId": layer,
                          "agolUrl": f"{BASE}/portal/home/item.html?id={item}"}}


@pytest.fixture
def fake(monkeypatch):
    calls = []
    items = {
        "IMG": {"url": f"{BASE}/server/rest/services/pH/ImageServer", "extent": [[28.8, -2.8], [30.9, -1.0]]},
        "MAP": {"url": f"{BASE}/server/rest/services/LST/MapServer", "extent": [[28.8, -2.8], [30.9, -1.0]]},
        "FAR": {"url": "https://gis.other.rw/server/rest/services/X/MapServer"},
    }

    def get(url, params=None, headers=None, timeout=None):
        calls.append((url, dict(params or {})))
        if "/content/items/" in url:
            return R(items[url.rsplit("/", 1)[1]])
        if url.endswith("/LST/ImageServer"):            # a map service without an image service next to it
            return R({"error": {"code": 404, "message": "Service not found"}})
        if url.endswith("/ImageServer"):
            return R({"extent": {"xmin": 0, "ymin": 0, "xmax": 200000, "ymax": 100000, "spatialReference": {"wkid": 32735}},
                      "pixelSizeX": 10, "pixelSizeY": 10, "bandCount": 1, "pixelType": "U8",
                      "maxImageWidth": 4100, "maxImageHeight": 15000})
        if url.endswith("/MapServer"):
            return R({"maxImageWidth": 4096, "maxImageHeight": 4096})
        if url.endswith("/MapServer/0"):
            return R({"extent": {"xmin": 0, "ymin": 0, "xmax": 300, "ymax": 100, "spatialReference": {"wkid": 3857}}})
        if url.endswith(("/exportImage", "/export")):
            return R(None, TIFF)
        raise AssertionError(url)

    monkeypatch.setattr("requests.get", get)
    return calls


def test_image_service_keeps_pixel_values_and_is_capped(fake):
    out = data_package.agol_raster(table("IMG"))
    assert out["bytes"] == TIFF and out["ext"] == ".tif"
    exp = [p for u, p in fake if u.endswith("/exportImage")][0]
    assert exp["size"] == "4100,2050"                  # 20000 x 10000 px native, capped by the service
    assert exp["interpolation"] == "RSP_NearestNeighbor" and exp["bboxSR"] == 32735
    assert "original pixel values" in out["note"]
    assert out["info"]["bands"][0]["pixelType"] == "U8"


def test_map_image_layer_is_a_drawn_picture(fake):
    out = data_package.agol_raster(table("MAP"), max_px=2048)
    exp = [p for u, p in fake if u.endswith("/export")][0]
    assert exp["layers"] == "show:0" and exp["size"] == "2048,683"
    assert "not the original pixel values" in out["note"]


def test_never_sends_the_token_to_another_server(fake):
    with pytest.raises(data_package.PackageError, match="another server"):
        data_package.agol_raster(table("FAR"))
    assert not any("gis.other.rw" in u for u, _ in fake)


def test_read_dataset_routes_images_to_arcgis(fake):
    assert data_package.read_dataset(table("IMG"))["raster"]["bytes"] == TIFF


def _png(w=40, h=20):
    import io
    from PIL import Image
    b = io.BytesIO()
    Image.new("RGBA", (w, h), (200, 30, 30, 255)).save(b, format="PNG")
    return b.getvalue()


def _fake_export(monkeypatch, export, wkid=4326):
    """GeoHub where the MapServer export answers with `export(params)`."""
    def get(url, params=None, headers=None, timeout=None):
        if "/content/items/" in url:
            return R({"url": f"{BASE}/server/rest/services/LST/MapServer", "extent": [[28.8, -2.8], [30.9, -1.0]]})
        if url.endswith("/ImageServer"):                 # no image service next to the map service
            return R({"error": {"code": 404, "message": "Service not found"}})
        if url.endswith("/MapServer"):
            return R({"maxImageWidth": 4096, "maxImageHeight": 4096})
        if url.endswith("/MapServer/0"):
            return R({"extent": {"xmin": 28.8, "ymin": -2.8, "xmax": 30.9, "ymax": -1.0, "spatialReference": {"wkid": wkid}}})
        if url.endswith("/export"):
            return export(params or {})
        if url.startswith(f"{BASE}/server/rest/directories/"):
            return R(None, _png())
        raise AssertionError(url)
    monkeypatch.setattr("requests.get", get)


def _check_geotiff(blob, epsg):
    import rasterio
    from rasterio.io import MemoryFile
    with MemoryFile(blob) as m, m.open() as ds:
        assert ds.crs.to_epsg() == epsg
        assert ds.count == 4
        return ds.bounds


def test_png_from_f_image_becomes_a_geotiff(monkeypatch):
    # f=json not supported here; f=image answers with a PNG (the GeoHub case)
    _fake_export(monkeypatch, lambda p: R(None, b"<html>") if p.get("f") == "json" else R(None, _png()))
    out = data_package.agol_raster(table("MAP"))
    b = _check_geotiff(out["bytes"], 4326)
    assert abs(b.left - 28.8) < 1e-9 and abs(b.top + 1.0) < 1e-9 and abs(b.bottom + 2.8) < 1e-9
    assert "made into a GeoTIFF" in out["note"]


def test_f_json_href_is_used_first(monkeypatch):
    calls = []

    def export(p):
        calls.append(p.get("f"))
        return R({"href": f"{BASE}/server/rest/directories/arcgisoutput/x.png",
                  "extent": {"xmin": 28.7, "ymin": -2.9, "xmax": 31.0, "ymax": -0.9}})
    _fake_export(monkeypatch, export)
    out = data_package.agol_raster(table("MAP"))
    b = _check_geotiff(out["bytes"], 4326)
    assert calls == ["json"] and abs(b.left - 28.7) < 1e-9          # the extent ArcGIS reports is used


def test_web_mercator_wkid_102100(monkeypatch):
    _fake_export(monkeypatch, lambda p: R(None, _png()) if p.get("f") == "image" else R({"error": {"message": "no"}}), wkid=102100)
    _check_geotiff(data_package.agol_raster(table("MAP"))["bytes"], 3857)


def test_clear_error_when_nothing_usable(monkeypatch):
    _fake_export(monkeypatch, lambda p: R({"error": {"message": "Export not allowed"}}))
    with pytest.raises(data_package.PackageError, match="Export not allowed"):
        data_package.agol_raster(table("MAP"))


def test_map_images_ask_for_png_and_retry_a_broken_transfer(monkeypatch):
    import requests
    seen, broken = [], [True]

    def export(p):
        seen.append((p.get("f"), p.get("format")))
        if p.get("f") == "json":
            return R({"error": {"message": "json not here"}})
        if broken[0]:                       # first image transfer is cut off half-way
            broken[0] = False
            raise requests.exceptions.ChunkedEncodingError("Connection broken: IncompleteRead")
        return R(None, _png())
    _fake_export(monkeypatch, export)
    monkeypatch.setattr("time.sleep", lambda s: None)
    out = data_package.agol_raster(table("MAP"))
    _check_geotiff(out["bytes"], 4326)
    assert all(fmt == "png32" for _, fmt in seen) and [f for f, _ in seen].count("image") == 2


def test_big_multiband_image_stays_within_the_memory_budget(fake, monkeypatch):
    real = __import__("requests").get

    def get(url, params=None, headers=None, timeout=None):
        if url.endswith("/ImageServer"):
            fake.append((url, {}))
            return R({"extent": {"xmin": 0, "ymin": 0, "xmax": 200000, "ymax": 200000, "spatialReference": {"wkid": 32735}},
                      "pixelSizeX": 1, "pixelSizeY": 1, "bandCount": 4, "pixelType": "F32",
                      "maxImageWidth": 15000, "maxImageHeight": 15000})
        return real(url, params=params, headers=headers, timeout=timeout)
    monkeypatch.setattr("requests.get", get)
    out = data_package.agol_raster(table("IMG"))
    exp = [p for u, p in fake if u.endswith("/exportImage")][0]
    w, h = map(int, exp["size"].split(","))
    assert w * h * 4 * 4 <= data_package.RASTER_EXPORT_MAX_MB * 1048576
    assert exp["compression"] == "LZ77" and "Reduced to" in out["note"]


def test_unexpected_failure_is_a_readable_message_without_the_token(monkeypatch):
    def get(url, params=None, headers=None, timeout=None):
        raise RuntimeError(f"boom at {url}?f=json&token=SECRET123")
    monkeypatch.setattr("requests.get", get)
    with pytest.raises(data_package.PackageError) as e:
        data_package.read_dataset(table("IMG"))
    assert "RuntimeError" in str(e.value) and "SECRET123" not in str(e.value)
