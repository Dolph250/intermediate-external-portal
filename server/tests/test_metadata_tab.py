"""Metadata tab: custom properties that the description already states are not repeated."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import public_api as P  # noqa: E402

DESC = ("<p><strong>Summary:</strong> Bus stops in Kigali.</p><p><strong>Data provider:</strong> RURA</p>"
        "<p><strong>Frequency:</strong> Irregular / one-off</p>"
        "<p><strong>Methodology:</strong> Points digitised from GPS survey of bus stops by RURA in 2024 and loaded into PostGIS.</p>")
EXT = {"dataProvider": "RURA", "updateFrequency": "Irregular/one-off", "productType": "Derived",
       "methodology": "Points digitised from a GPS survey of bus stops by RURA in 2024, loaded into PostGIS.",
       "crs": "EPSG:4326", "geohubCataloguedBy": "someone"}


def test_description_repeats_are_dropped(monkeypatch):
    monkeypatch.setattr(P, "_prop_defs", lambda entity="table": {})
    keys = [p["key"] for p in P._without_description_repeats(P._public_metadata(EXT), DESC)]
    assert keys == ["productType", "crs"]


def test_without_description_everything_public_stays(monkeypatch):
    monkeypatch.setattr(P, "_prop_defs", lambda entity="table": {})
    keys = {p["key"] for p in P._without_description_repeats(P._public_metadata(EXT), "")}
    assert keys == {"dataProvider", "updateFrequency", "productType", "methodology", "crs"}


def test_only_allow_listed_table_properties_are_published(monkeypatch):
    """The real GeoHub property set: internal fields never reach the public portal."""
    monkeypatch.setattr(P, "_prop_defs", lambda entity="table": {})
    ext = {"dataProvider": "WASAC", "agolUrl": "https://gh.space.gov.rw/portal/home/item.html?id=6e01",
           "agolItemId": "6e01", "agolLayerId": "1", "agolKind": "Feature Layer", "agolOwner": "service.account",
           "agolSharing": "org", "agolVisibleScale": "All scales", "geohubCataloguedBy": "Ishimwe Samuel (ishimwesam2)",
           "geohubUpdatedBy": "x (y), 2026-10-26", "isReady": ["True"], "someNewInternalField": "secret",
           "agolRecordCount": "5982862",
           "dataqualityNotes": "**Known issues**\n- Province misspelled [confirm why].\n\n**Results:** score 72%. "
                               "Decision: returned to provider; stays Internal.",
           "methodology": "**Processing** (reconstructed; confirm with the producer). Points joined to villages."}
    props = {p["key"]: p["value"] for p in P._public_metadata(ext)}
    assert set(props) == {"dataProvider", "agolRecordCount", "dataqualityNotes", "methodology"}
    assert props["agolRecordCount"] == "5,982,862"
    assert "Decision" not in props["dataqualityNotes"] and "confirm" not in props["dataqualityNotes"]
    assert props["dataqualityNotes"].startswith("**Known issues**\n- Province misspelled")
    assert "confirm" not in props["methodology"]


def test_column_properties_are_not_limited_to_the_table_list(monkeypatch):
    monkeypatch.setattr(P, "_prop_defs", lambda entity="table": {})
    keys = {p["key"] for p in P._public_metadata({"unit": "m²", "measurementMethod": "GPS", "updatedBy": "x"}, "tableColumn")}
    assert keys == {"unit", "measurementMethod"}
