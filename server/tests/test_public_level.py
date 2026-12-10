"""A dataset or column marked Public by tag OR by its "Classification level" custom property."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import access_api as A  # noqa: E402
import public_api as P  # noqa: E402
from tests.patching import patch_access  # noqa: E402
from patching import patch_everywhere  # noqa: E402


def table(tags=(), **ext):
    return {"name": "t", "fullyQualifiedName": "s.d.p.t",
            "tags": [{"tagFQN": x, "source": "Classification"} for x in tags], "extension": ext, "columns": []}


def test_property_alone_publishes(monkeypatch):
    patch_everywhere(monkeypatch, P, "REQUIRE_APPROVAL", True)
    assert P.publish_blocker(table(classificationLevel="Public")) is None
    assert P.publish_blocker(table(accessLevel=["Public"])) is None
    assert P.publish_blocker(table(tags=("Data Classification.Public",))) is None


def test_hiding_wins_over_public(monkeypatch):
    patch_everywhere(monkeypatch, P, "REQUIRE_APPROVAL", True)
    assert P.publish_blocker(table(tags=("Data Classification.Public",), classificationLevel="Internal")) \
        == "classificationLevel = Internal"
    assert P.publish_blocker(table(tags=("Data Classification.Public", "RSA_Access.Internal"))) \
        == "tagged RSA_Access.Internal"
    assert P.publish_blocker(table(classificationLevel="Public", isReady=["False"])) == "not ready"


def test_unmarked_is_hidden_with_a_clear_reason(monkeypatch):
    patch_everywhere(monkeypatch, P, "REQUIRE_APPROVAL", True)
    assert P.publish_blocker(table()).startswith("not classified Public")
    assert P.publish_blocker(table(featureType="Bus stops")).startswith("not classified Public")


def test_column_property_counts(monkeypatch):
    patch_access(monkeypatch, "COLUMN_RULE", "strict")
    t = table(classificationLevel="Public")
    t["columns"] = [{"name": "a", "extension": {"classificationLevel": "Public"}},
                    {"name": "b", "extension": {"classificationLevel": "Confidential"}},
                    {"name": "c"}]
    assert A.hidden_columns(t) == {"b", "c"}
    patch_access(monkeypatch, "COLUMN_RULE", "inherit")
    assert A.hidden_columns(t) == {"b"}
