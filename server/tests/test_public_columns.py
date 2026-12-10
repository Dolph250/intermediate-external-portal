"""Only columns classified Public leave RSA (PUBLIC_COLUMN_RULE)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import access_api as A  # noqa: E402
from tests.patching import patch_access  # noqa: E402


def col(name, *tags):
    return {"name": name, "tags": [{"tagFQN": t, "source": "Classification"} for t in tags]}


TABLE = {"tags": [{"tagFQN": "Data Classification.Public", "source": "Classification"}],
         "columns": [col("id_code", "Data Classification.Public"),
                     col("location_n", "RSA_Access.Public"),
                     col("altitude"),                                   # not classified
                     col("phone", "Data Classification.Internal"),
                     col("owner_id", "Data Classification.Public", "PII.Sensitive"),   # hiding label wins
                     col("water_sour", "Theme.Water"),                  # a theme is not a level
                     {"name": "geom", "tags": [{"tagFQN": "Public", "source": "Glossary"}]}]}


def test_strict_shares_only_columns_classified_public(monkeypatch):
    patch_access(monkeypatch, "COLUMN_RULE", "strict")
    assert A.hidden_columns(TABLE) == {"altitude", "phone", "owner_id", "water_sour", "geom"}


def test_inherit_follows_the_public_dataset_for_unclassified_columns(monkeypatch):
    patch_access(monkeypatch, "COLUMN_RULE", "inherit")
    assert A.hidden_columns(TABLE) == {"phone", "owner_id"}
    internal = dict(TABLE, tags=[{"tagFQN": "Data Classification.Internal", "source": "Classification"}])
    assert "altitude" in A.hidden_columns(internal)


def test_off_keeps_the_old_rule(monkeypatch):
    patch_access(monkeypatch, "COLUMN_RULE", "off")
    assert A.hidden_columns(TABLE) == {"phone", "owner_id"}
