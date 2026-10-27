"""GeoHub layers on the public portal: isReady Yes, no hiding tag, AND shared with Everyone on GeoHub."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("GEOHUB_ARCGIS_URL", "https://gh.example.rw/portal")
import public_api as P  # noqa: E402

GH = "https://gh.example.rw/portal/home/item.html?id="


def t(name, sharing=None, ready="True", tags=(), raster=False, url=GH):
    ext = {"isReady": [ready]}
    if sharing is not None:
        ext.update(agolItemId="i" + name, agolUrl=url + name, agolSharing=sharing)
    if raster:
        ext["agolKind"] = "raster"
    return {"id": name, "name": name, "fullyQualifiedName": f"RSA_GeoHub_Enterprise.geohub.layers.{name}",
            "tags": [{"tagFQN": x} for x in tags], "columns": [], "extension": ext,
            "service": {"name": "RSA_GeoHub_Enterprise"}}


def test_geohub_needs_public_sharing(monkeypatch):
    tables = [t("lava", "public", tags=("Theme.Imagery", "Data Classification.Public"), raster=True),
              t("forest", "org", tags=("Theme.Imagery",), raster=True),
              t("cabin", "public", ready="False", tags=("Theme.Electricity",)),
              t("grid", "public", tags=("Theme.Electricity", "Data Classification.Internal")),
              t("disa_bus", "org", url="https://disa.maps.arcgis.com/home/item.html?id="),
              t("gisdb_roads")]
    monkeypatch.setattr(P, "_om", lambda path, params: {"data": tables, "paging": {}})
    monkeypatch.setattr(P, "PUBLIC_SCHEMAS", ["x"])
    rows = {r["name"]: r for r in P._load_catalogue()}
    assert set(rows) == {"lava", "disa_bus", "gisdb_roads"}
    assert rows["lava"]["theme"] == "Imagery" and rows["lava"]["dataType"] == "Raster"


def test_rule_can_be_switched_off(monkeypatch):
    monkeypatch.setattr(P, "REQUIRE_ARCGIS_PUBLIC", set())
    assert not P._arcgis_not_public(t("forest", "org"))
