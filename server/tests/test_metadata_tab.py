"""Metadata tab: only the public table fields, by display name; column properties under Details."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import public_api as P  # noqa: E402
from patching import patch_everywhere  # noqa: E402

DESC = ("<p><strong>Summary:</strong> Bus stops in Kigali.</p><p><strong>Data provider:</strong> RURA</p>"
        "<p><strong>Frequency:</strong> Irregular / one-off</p>"
        "<p><strong>Methodology:</strong> Points digitised from GPS survey of bus stops by RURA in 2024 and loaded into PostGIS.</p>")
EXT = {"dataProvider": "RURA", "updateFrequency": "Irregular/one-off", "productType": "Derived",
       "methodology": "Points digitised from a GPS survey of bus stops by RURA in 2024, loaded into PostGIS.",
       "crs": "EPSG:4326", "geohubCataloguedBy": "someone"}


def test_table_fields_use_display_names_in_order(monkeypatch):
    """View More Metadata: the table's custom properties, by display name, none dropped for the description."""
    patch_everywhere(monkeypatch, P, "_prop_defs", lambda entity="table": {})
    props = P._public_metadata(EXT)
    assert [p["label"] for p in props] == ["Published", "Temporal extent – Start", "Temporal extent – End",
                                           "Coordinate reference system", "Data Provider", "Methodology",
                                           "Product type", "Frequency"]
    assert not any(p["label"].lower().startswith("agol") for p in props)


def test_only_allow_listed_table_properties_are_published(monkeypatch):
    """The real GeoHub property set: internal fields never reach the public portal."""
    patch_everywhere(monkeypatch, P, "_prop_defs", lambda entity="table": {})
    ext = {"dataProvider": "WASAC", "agolUrl": "https://gh.space.gov.rw/portal/home/item.html?id=6e01",
           "agolItemId": "6e01", "agolLayerId": "1", "agolKind": "Feature Layer", "agolOwner": "service.account",
           "agolSharing": "org", "agolVisibleScale": "All scales", "geohubCataloguedBy": "Ishimwe Samuel (ishimwesam2)",
           "geohubUpdatedBy": "x (y), 2026-10-26", "isReady": ["True"], "someNewInternalField": "secret",
           "agolRecordCount": "5982862",
           "dataqualityNotes": "**Known issues**\n- Province misspelled [confirm why].\n\n**Results:** score 72%. "
                               "Decision: returned to provider; stays Internal.",
           "methodology": "**Processing** (reconstructed; confirm with the producer). Points joined to villages."}
    props = {p["key"]: p["value"] for p in P._public_metadata(ext)}
    assert set(props) == {"dataProvider", "agolRecordCount", "dataqualityNotes", "methodology",
                          "agolKind", "agolVisibleScale", "agolCreated", "temporalStart", "temporalEnd"}          # Kind and Visible Scale are public fields
    assert props["agolRecordCount"] == "5,982,862"
    assert "Decision" not in props["dataqualityNotes"] and "confirm" not in props["dataqualityNotes"]
    assert props["dataqualityNotes"].startswith("**Known issues**\n- Province misspelled")
    assert "confirm" not in props["methodology"]


def test_column_properties_are_not_limited_to_the_table_list(monkeypatch):
    patch_everywhere(monkeypatch, P, "_prop_defs", lambda entity="table": {})
    keys = {p["key"] for p in P._public_metadata({"unit": "m²", "measurementMethod": "GPS", "updatedBy": "x"}, "tableColumn")}
    assert keys == {"unit", "measurementMethod"}


def test_dates_are_always_shown_and_normalised():
    """Published and the temporal extent: always present, "Not available" when empty, YYYY-MM-DD."""
    f = {x["label"]: x for x in P.access.dataset_package.public_fields(
        {"agolCreated": "1781481600000", "temporalStart": "05/01/2025"})}
    assert f["Published"]["value"] == "2026-06-15" and f["Published"]["group"] == "Dates"
    assert f["Temporal extent – Start"]["value"] == "2025-05-01"
    assert f["Temporal extent – End"]["value"] == "Not available"
