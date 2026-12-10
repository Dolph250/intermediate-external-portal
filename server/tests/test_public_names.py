"""Visitors never see a catalogue identifier: answers carry public names, requests may use them."""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("GEOHUB_DATA", tempfile.mkdtemp())
os.environ.setdefault("PUBLIC_ID_SECRET", "test-secret")
import public_api as P  # noqa: E402
import public_ids  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from patching import patch_everywhere  # noqa: E402

FQN = "RSA_GeoHub_Enterprise.geohub.layers.Water_Water_Tanks"
ROW = {"fqn": FQN, "name": "Water_Water_Tanks", "title": "Water Tanks of Rwanda", "theme": "Water",
       "restricted": False, "tags": [], "_tags": [], "published": True}


def _setup(monkeypatch):
    patch_everywhere(monkeypatch, P, "catalogue", lambda: [ROW])
    patch_everywhere(monkeypatch, P, "_with_stats", lambda rows: [dict(r) for r in rows])
    P._names.update(at=0, fwd={})


def test_list_shows_public_names_only(monkeypatch):
    _setup(monkeypatch)
    r = TestClient(P.app).get("/datasets")
    assert r.status_code == 200
    assert "RSA_GeoHub_Enterprise" not in r.text and "geohub.layers" not in r.text
    name = r.json()["datasets"][0]["fqn"]
    assert name.startswith("water-tanks-of-rwanda-") and public_ids.resolve(name) == FQN


def test_public_name_opens_the_dataset(monkeypatch):
    _setup(monkeypatch)
    seen = {}

    def fake_find(fqn, authorization="", session=""):
        seen["fqn"] = fqn
        return ROW
    patch_everywhere(monkeypatch, P, "find", fake_find)
    patch_everywhere(monkeypatch, P, "_om", lambda *a, **k: {"views": 1})
    name = public_ids.slug(FQN, ROW["title"], ROW["theme"])
    # the title part may change: only the code counts
    other = "old-title-" + public_ids.code(FQN)
    for n in (name, other):
        r = TestClient(P.app).post(f"/datasets/{n}/share", json={"platform": "x", "dataset": n})
        assert seen.get("fqn") == FQN, r.text
        assert FQN not in r.text


def test_identifier_text_inside_answers_is_hidden():
    P._names.update(at=0, fwd={})
    P._names["at"] = 10 ** 12                      # use the list as it is (no catalogue call)
    P._names.update(fwd={FQN: "water-tanks-of-rwanda-x"}, svc={"RSA_GeoHub_Enterprise"},
                    rx=__import__("re").compile(r"(?<![\w.\-])(" + __import__("re").escape(FQN)
                                                + r"|RSA_GeoHub_Enterprise\.[\w\-]+\.[\w\-]+\.[\w\-]+)(?![\w\-])"))
    out = P.hide_identifiers('{"a": "' + FQN + '", "b": "see /datasets/RSA_GeoHub_Enterprise.geohub.layers.Other_One?tab=1"}')
    assert "RSA_GeoHub_Enterprise" not in out and "water-tanks-of-rwanda-x" in out
    P._names.update(at=0, fwd={})
