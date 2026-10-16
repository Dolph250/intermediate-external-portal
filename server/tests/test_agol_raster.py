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
