"""Which GeoHub datasets the public portal publishes."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("GEOHUB_ARCGIS_URL", "https://gh.space.gov.rw/portal")
import public_api as P  # noqa: E402
import access_api as A  # noqa: E402
import pytest  # noqa: E402
from patching import patch_everywhere  # noqa: E402


@pytest.fixture(autouse=True)
def geohub(monkeypatch):
    # other tests point GEOHUB_ARCGIS_URL elsewhere: pin "this item is on GeoHub"
    import arcgis_sources
    monkeypatch.setattr(arcgis_sources, "for_table", lambda t: type("S", (), {"key": "geohub"})())
    patch_everywhere(monkeypatch, P, "REQUIRE_ARCGIS_PUBLIC", {"geohub"})


def t(sharing, ready="True", label=None):
    tags = [{"tagFQN": "Theme.Imagery", "source": "Classification"}]
    if label:
        tags.append({"tagFQN": f"Data Classification.{label}", "source": "Classification"})
    return {"name": "x", "fullyQualifiedName": "RSA_GeoHub_Enterprise.geohub.layers.x", "tags": tags,
            "extension": {"agolItemId": "abc", "agolUrl": "https://gh.space.gov.rw/portal/home/item.html?id=abc",
                          "agolSharing": sharing, "isReady": [ready]}}


def published(x):
    return not A.publicly_hidden(x) and not P._arcgis_not_public(x)


def test_geohub_public_and_ready_is_published():
    assert published(t("public"))


def test_org_only_is_hidden_unless_classified_public():
    assert not published(t("org"))
    assert published(t("org", label="Public"))


def test_classification_never_overrides_not_ready_or_hiding_labels():
    assert not published(t("org", ready="False", label="Public"))
    assert not published(t("public", label="Internal"))
    assert not published(t("public", label="Confidential"))
