"""The metadata file in a download: RSA-format summary as fields, no private properties."""
import io
import json
import os
import sys
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import dataset_package as D  # noqa: E402

TABLE = {
    "name": "Electricity_LV_Line", "displayName": "Low-voltage (LV) distribution lines — Rwanda",
    "fullyQualifiedName": "RSA_GeoHub_Enterprise.geohub.layers.Electricity_LV_Line",
    "description": "<p>This dataset incorporates low-voltage (LV) lines for Rwanda.</p>"
                   "<p><strong>Typical uses:</strong> Electrification planning.</p>"
                   "<p><strong>Metadata summary</strong></p>"
                   "<p><strong>Data provider:</strong> Rwanda Energy Group (REG)</p><p><strong>Version:</strong> 1.0</p>",
    "tags": [{"tagFQN": "Theme.Electricity"}],
    "owners": [{"name": "EO_Team", "type": "team"}, {"name": "jdoe", "displayName": "John Doe", "type": "user"}],
    "columns": [{"name": "voltage", "dataType": "DOUBLE", "description": "<p>Voltage in <b>kV</b>.</p>"}],
    "extension": {"dataProvider": "REG", "agolSummary": "LV lines", "agolCredits": "REG", "isReady": ["True"],
                  "geohubCataloguedBy": "Adolphe Mugabo (adoizere)", "geohubUpdatedBy": "x, 2026", "agolOwner": "EA_Apps_Owner",
                  "agolItemId": "abc", "agolUrl": "https://gh/portal/item", "contactEmail": "a@b.rw", "agolScale": "1:5,000"},
}


def test_metadata_is_clean_and_structured():
    body, _, _ = D.build_export(TABLE, "csv", cols=["voltage"], rows=[[0.4]], total=1, req={"email": "v@x"})
    z = zipfile.ZipFile(io.BytesIO(body))
    assert "Electricity_LV_Line_attributes.csv" in z.namelist()
    m = json.loads(z.read("Electricity_LV_Line_metadata.json"))
    assert m["description"].startswith("This dataset incorporates") and "<p>" not in m["description"]
    assert m["metadataSummary"]["Data provider"] == "Rwanda Energy Group (REG)"
    assert m["metadataSummary"]["Typical uses"] == "Electrification planning."
    assert m["properties"] == {"Credits": "REG", "Scale": "1:5,000", "Summary": "LV lines", "Data Provider": "REG",
                               "Published": "Not available", "Temporal extent – Start": "Not available",
                               "Temporal extent – End": "Not available"}
    assert "identifier" not in m and "source" not in m                   # no Identifier, no Source system
    txt = z.read("Electricity_LV_Line_metadata.txt").decode()
    assert "Data Provider: REG" in txt and "agol" not in txt
    assert "RSA_GeoHub_Enterprise" not in txt
    assert m["owners"] == ["EO_Team"]                                   # no person's name
    assert m["columns"][0]["description"] == "Voltage in kV."
    attrs = z.read("Electricity_LV_Line_attributes.csv").decode("utf-8-sig")
    assert "voltage,DOUBLE,Voltage in kV.,yes" in attrs
    readme = z.read("README.md").decode()
    assert "RSA_GeoHub_Enterprise" not in readme and "Source system" not in readme and "agol" not in readme
    assert "adoizere" not in readme and "EA_Apps_Owner" not in readme and "a@b.rw" not in readme
