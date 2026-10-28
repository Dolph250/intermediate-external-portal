"""Accessibility read from the internal catalogue's /explore list (server to server)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import public_api as P  # noqa: E402


def t(fqn, tags=()):
    return {"name": fqn.rsplit(".", 1)[-1], "fullyQualifiedName": fqn,
            "tags": [{"tagFQN": x, "source": "Classification"} for x in tags], "extension": {}, "columns": []}


ROWS = {"a.b.c.pub": {"fqn": "a.b.c.pub", "public": "Published"},
        "a.b.c.hid": {"fqn": "a.b.c.hid", "public": "Hidden: Internal"}}


def test_internal_verdict_is_followed(monkeypatch):
    monkeypatch.setattr(P, "internal_status", lambda: ROWS)
    monkeypatch.setattr(P, "REQUIRE_APPROVAL", True)
    assert P.publish_blocker(t("a.b.c.pub", ["Data Classification.Public"])) is None
    assert P.publish_blocker(t("a.b.c.hid", ["Data Classification.Public"])) == "internal catalogue: Hidden: Internal"
    assert P.publish_blocker(t("a.b.c.new", ["Data Classification.Public"])) == "not in the internal catalogue"
    # internal says Published but it is not classified Public: still hidden (only Public datasets go out)
    assert P.publish_blocker(t("a.b.c.pub")).startswith("not classified Public")


def test_without_internal_catalogue_own_rules_apply(monkeypatch):
    monkeypatch.setattr(P, "internal_status", lambda: None)
    monkeypatch.setattr(P, "REQUIRE_APPROVAL", True)
    assert P.publish_blocker(t("x.y.z.q", ["Data Classification.Public"])) is None


def test_internal_status_reads_explore_with_service_key(monkeypatch):
    seen = {}

    class R:
        status_code = 200
        def raise_for_status(self): pass
        def json(self): return {"tables": list(ROWS.values())}

    def fake_get(url, params=None, headers=None, timeout=None):
        seen.update(url=url, headers=headers)
        return R()
    monkeypatch.setattr(P, "INTERNAL_CATALOGUE_URL", "https://example/portal-api")
    monkeypatch.setattr(P, "GEOHUB_SERVICE_KEY", "k")
    monkeypatch.setattr(P.requests, "get", fake_get)
    P._internal.update(at=0, rows=None)
    assert set(P.internal_status()) == set(ROWS)
    assert seen["url"] == "https://example/portal-api/explore" and seen["headers"]["X-GeoHub-Service"] == "k"
    P._internal.update(at=0, rows=None)
