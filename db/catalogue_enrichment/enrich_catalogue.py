#!/usr/bin/env python3
"""
enrich_catalogue.py - richer, consistent dataset descriptions for GeoHub (Collate),
following the GeoHub Metadata Profile v1.0 and the style of data.gov.rw.

Each table description becomes:

    <summary: what the dataset is>                      (first paragraph - shown on cards)
    Typical uses: ...
    Units / Sharing / Data contact
    Metadata summary: features covered, geographic coverage, time period, frequency,
                      how it was produced, product type, geometry and coordinates,
                      data provider, format, access
    Known limitations: ...

Steps
  1. python enrich_catalogue.py workbook
        -> catalogue_profile.xlsx: one row per table, pre-filled. Amber cells end in
           "[confirm]": check them, delete the marker (or correct the value). Fill blanks
           you know (data contact, temporal extent, ...). Blank lines are not published.
  2. python enrich_catalogue.py build --export databaseSchema.csv
        -> databaseSchema_enriched.csv in the same format as Collate's export: every
           value is kept exactly as exported except the table descriptions (and, with
           --with-properties, the custom properties). Values still marked [confirm] are
           left out and listed. Also writes descriptions_preview.html to read them all.
  3. Update Collate through the API (changes only the descriptions):
         python enrich_catalogue.py push            dry run
         python enrich_catalogue.py push --apply
     Avoid importing the CSV in the Collate UI: the import re-saves every table and Collate
     then drops the stored sample rows and profiles (rerun profile_gisdb.py to restore them).

Optional
  python enrich_catalogue.py create-properties [--apply]
        creates the profile's custom properties on the Table type (dataProvider, featureType,
        adminLevel, region, ...). Needed before --with-properties / push --with-properties.

Settings (D:\\dbinfra\\collate\\.env or environment): COLLATE_HOST, COLLATE_TOKEN
Needs: pip install openpyxl requests
"""
import argparse
import csv
import html
import json
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import profile_data as P  # noqa: E402

CONFIRM = "[confirm]"
WORKBOOK = HERE / "catalogue_profile.xlsx"

# --------------------------------------------------------------------- vocabularies (Annex A)
VOCAB = {
    "adminLevel": ["National", "Province", "District", "Sector", "Cell", "Village"],
    "region": ["Kigali City", "Northern Province", "Southern Province", "Eastern Province",
               "Western Province", "Multiple provinces / national"],
    "updateFrequency": ["Daily", "Weekly", "Monthly", "Quarterly", "Annually", "Irregular / one-off"],
    "fileFormat": ["Shapefile", "KML / KMZ", "GeoJSON", "GeoPackage", "File geodatabase", "CSV", "Excel", "JSON",
                   "GeoTIFF", "Cloud-Optimized GeoTIFF", "JPEG 2000", "SAFE", "NetCDF", "HDF5",
                   "Database table", "API", "PDF"],
    "productType": ["Source", "Derived", "Analytical", "Reference", "Intermediate"],
    "geometryType": ["Point", "Line", "Polygon", "Mixed", "Raster"],
    "accessLevel": ["Public", "Internal", "Confidential", "Restricted", "Classified"],
    "theme": ["Electricity", "Telecom", "Transport", "Water", "Social services", "Boundaries", "Agriculture",
              "Land cover and land use", "Environment and climate", "Imagery"],
}
PRODUCT_MEANING = {
    "Source": "data as received from the provider, before RSA processing",
    "Derived": "produced from source datasets by processing or extraction",
    "Analytical": "the result of analysis or modelling, such as indicators",
    "Reference": "authoritative base data used by other datasets",
    "Intermediate": "a temporary output of a processing step, not intended for end use",
}
SHARING = {
    "Public": "Open data. Anyone can view it on the RSA Geospatial Data Portal and download it after a short "
              "request; please cite the Rwanda Space Agency as the source.",
    "Internal": "For RSA and partner staff only; not published on the public portal.",
    "Confidential": "Shared only with approved users; each access request is reviewed by the Data Owner.",
    "Restricted": "Shared with named individuals only, approved by the Data Owner and reviewed periodically.",
    "Classified": "Not shared; access requires written authorisation from RSA senior management.",
}
ACCESS_WHO = {
    "Public": "everyone, including the public portal", "Internal": "logged-in RSA users",
    "Confidential": "approved users", "Restricted": "named individuals", "Classified": "cleared individuals",
}
COVERAGE = {"National": "National (Rwanda)", "Province": "Province level", "District": "District level",
            "Sector": "Sector level", "Cell": "Cell level", "Village": "Village level"}

# custom properties of the profile (Section 11) recorded on the Table entity
PROPERTIES = [  # name, type, description
    ("dataProvider", "string", "Institution that produced or supplied the data."),
    ("featureType", "string", "Real-world features the dataset describes."),
    ("adminLevel", "enum", "Administrative level of the spatial extent."),
    ("region", "enum", "Region covered."),
    ("boundingBox", "string", "Bounding box in decimal degrees: W, S, E, N."),
    ("temporalStart", "date-cp", "Start of the period the data describes."),
    ("temporalEnd", "date-cp", "End of the period the data describes."),
    ("updateFrequency", "enum", "How often the data is collected or updated."),
    ("methodology", "markdown", "How the dataset was produced, including lineage."),
    ("fileFormat", "enum", "Technical format of the data."),
    ("productType", "enum", "Source, derived, analytical, reference or intermediate."),
    ("datasetVersion", "string", "Version of the dataset."),
    ("crs", "string", "Coordinate reference system (EPSG code)."),
    ("geometryType", "enum", "Kind of spatial feature."),
    ("spatialResolution", "string", "Pixel size or mapping scale."),
    ("qualityNotes", "markdown", "Known gaps, placeholder values, errors and data quality results."),
]
PROPERTY_KEYS = [p[0] for p in PROPERTIES]


# --------------------------------------------------------------------- helpers
def load_env():
    for f in (Path.cwd() / ".env", HERE / ".env"):
        if f.exists():
            for line in f.read_text(encoding="utf-8").splitlines():
                if "=" in line and not line.strip().startswith("#"):
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip().strip('"'))


def confirmed(value):
    """The value if it is ready to publish, else None (blank or still marked [confirm])."""
    if value is None:
        return None
    v = str(value).strip()
    if not v or CONFIRM in v:
        return None
    return v


def esc(s):
    return html.escape(str(s), quote=False)


def profile_rows():
    rows = []
    for name in sorted(P.PROFILES):
        r = dict(P.DEFAULTS)
        r.update(P.PROFILES[name])
        r["table"] = name
        rows.append(r)
    return rows


def read_workbook(path):
    from openpyxl import load_workbook
    ws = load_workbook(path, data_only=True)["Profile"]
    header = [c.value for c in ws[2]]
    keys = {label: key for key, label in P.FIELDS}
    out = {}
    for row in ws.iter_rows(min_row=3, values_only=True):
        if not row or not row[0]:
            continue
        rec = {"table": str(row[0]).strip()}
        for label, val in zip(header[2:], row[2:]):
            if label in keys:
                rec[keys[label]] = "" if val is None else str(val).strip()
        out[rec["table"]] = rec
    return out


# --------------------------------------------------------------------- the description
def compose(rec, title=None):
    """HTML description (Collate's rich-text editor stores HTML) + list of skipped fields."""
    g = lambda k: confirmed(rec.get(k))  # noqa: E731
    skipped = [k for k, _ in P.FIELDS if rec.get(k) and CONFIRM in str(rec.get(k))]
    parts = []
    if g("lead"):
        parts.append(f"<p>{esc(g('lead'))}</p>")
    if g("usage"):
        parts.append(f"<p><strong>Typical uses:</strong> {esc(g('usage'))}</p>")

    facts = []
    if g("units"):
        facts.append(f"<strong>Units:</strong> {esc(g('units'))}")
    if g("accessLevel") in SHARING:
        facts.append(f"<strong>Sharing:</strong> {esc(SHARING[g('accessLevel')])}")
    if g("dataContact"):
        facts.append(f"<strong>Data contact:</strong> {esc(g('dataContact'))}")
    if facts:
        parts.append("<p>" + "<br>".join(facts) + "</p>")

    summary = []
    add = lambda label, val: val and summary.append(f"<li><strong>{label}:</strong> {esc(val)}</li>")  # noqa: E731
    add("Features covered", g("featureType"))
    cov = [x for x in (COVERAGE.get(g("adminLevel") or "", g("adminLevel")), g("region")) if x]
    if cov and cov[-1] == "Multiple provinces / national" and cov[0] == "National (Rwanda)":
        cov = cov[:1]
    if g("boundingBox"):
        cov.append(f"bounding box {g('boundingBox')} (W, S, E, N)")
    add("Geographic coverage", "; ".join(cov) if cov else None)
    t0, t1 = g("temporalStart"), g("temporalEnd")
    add("Time period", f"{t0} to {t1}" if t0 and t1 else (t0 or t1))
    add("Frequency", g("updateFrequency"))
    add("How it was produced", g("methodology"))
    pt = g("productType")
    add("Product type", f"{pt} ({PRODUCT_MEANING[pt]})" if pt in PRODUCT_MEANING else pt)
    geo = " · ".join(x for x in (g("geometryType"), g("crs"), g("spatialResolution")) if x)
    add("Geometry and coordinates", geo or None)
    add("Data provider", g("dataProvider"))
    add("Format", f"{g('fileFormat')} (PostGIS, gisdb)" if g("fileFormat") == "Database table" else g("fileFormat"))
    add("Version", g("datasetVersion"))
    al = g("accessLevel")
    add("Access", f"{al} - visible to {ACCESS_WHO[al]}" if al in ACCESS_WHO else al)
    if summary:
        parts.append("<p><strong>Metadata summary</strong></p><ul>" + "".join(summary) + "</ul>")
    if g("qualityNotes"):
        parts.append(f"<p><strong>Known limitations:</strong> {esc(g('qualityNotes'))}</p>")
    return "".join(parts), skipped


def properties_for(rec):
    """Custom-property values ready to publish (confirmed only)."""
    ext = {}
    for k in PROPERTY_KEYS:
        v = confirmed(rec.get(k))
        if v:
            ext[k] = v
    return ext


# --------------------------------------------------------------------- 1. workbook
def cmd_workbook(a):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.worksheet.datavalidation import DataValidation
    from openpyxl.utils import get_column_letter

    titles = {}
    if a.export:
        for r in csv.DictReader(open(a.export, encoding="utf-8")):
            if r["entityType*"] == "table":
                titles[r["name*"]] = r["displayName"]
    wb = Workbook()
    ws = wb.active
    ws.title = "Profile"
    ws["A1"] = ("GeoHub metadata profile - one row per table. Amber = proposed value: check it and delete "
                "\"[confirm]\" (or correct it). Blank = unknown; that line is not published.")
    ws["A1"].font = Font(bold=True, color="0079A8")
    header = ["Table", "Display name"] + [label for _, label in P.FIELDS] + ["Still to confirm", "Preview (generated)"]
    ws.append(header)
    for c in ws[2]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="0079A8")
        c.alignment = Alignment(wrap_text=True, vertical="top")
    amber = PatternFill("solid", fgColor="FFE8B3")
    for rec in profile_rows():
        desc, skipped = compose(rec)
        plain = re.sub(r"<li>", "\n• ", desc)
        plain = re.sub(r"<br>|</p>", "\n", plain)
        plain = html.unescape(re.sub(r"<[^>]+>", "", plain)).strip()
        ws.append([rec["table"], titles.get(rec["table"], "")] + [rec.get(k, "") for k, _ in P.FIELDS]
                  + [", ".join(dict(P.FIELDS)[k] for k in skipped), plain])
        for c in ws[ws.max_row]:
            c.alignment = Alignment(wrap_text=True, vertical="top")
            if isinstance(c.value, str) and CONFIRM in c.value:
                c.fill = amber
    widths = {"A": 16, "B": 30}
    for i, (k, _) in enumerate(P.FIELDS, start=3):
        widths[get_column_letter(i)] = 60 if k in ("lead", "methodology", "qualityNotes", "units", "usage") else 22
    widths[get_column_letter(len(header) - 1)] = 30
    widths[get_column_letter(len(header))] = 90
    for col, w in widths.items():
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "C3"
    # dropdowns (the [confirm] variants stay valid until edited: validation shows a warning only)
    lists = wb.create_sheet("Lists")
    for j, (key, values) in enumerate(VOCAB.items(), start=1):
        lists.cell(1, j, key).font = Font(bold=True)
        for i, v in enumerate(values, start=2):
            lists.cell(i, j, v)
        col = next((i for i, (k, _) in enumerate(P.FIELDS, start=3) if k == key), None)
        if col:
            L = get_column_letter(j)
            dv = DataValidation(type="list", formula1=f"=Lists!${L}$2:${L}${len(values) + 1}",
                                allow_blank=True, showErrorMessage=True, errorStyle="warning")
            dv.add(f"{get_column_letter(col)}3:{get_column_letter(col)}500")
            ws.add_data_validation(dv)
    wb.save(a.out or WORKBOOK)
    print(f"Wrote {a.out or WORKBOOK} ({ws.max_row - 2} tables).")


# --------------------------------------------------------------------- 2. build import CSV
def records(a):
    if a.workbook and Path(a.workbook).exists():
        return read_workbook(a.workbook)
    print(f"(no workbook at {a.workbook} - using the built-in profile)")
    return {r["table"]: r for r in profile_rows()}


def merge_extension(existing, new):
    """Collate CSV extension format: key:value;key:value (values with ; or : are quoted)."""
    cur = {}
    for part in re.findall(r'(?:[^;"]|"[^"]*")+', existing or ""):
        if ":" in part:
            k, v = part.split(":", 1)
            cur[k.strip()] = v.strip().strip('"')
    cur.update(new)
    if "dataProvider" in new:                     # the public portal reads "provider"
        cur["provider"] = new["dataProvider"]
    q = lambda v: f'"{v}"' if re.search(r'[;:,"\n]', v) else v  # noqa: E731
    return ";".join(f"{k}:{q(v.replace(chr(10), ' '))}" for k, v in cur.items())


def cmd_build(a):
    recs = records(a)
    # read and write raw rows, so every row we do not touch stays exactly as Collate exported it
    with open(a.export, encoding="utf-8", newline="") as fh:
        raw = list(csv.reader(fh))
    head = raw[0]
    col = {name: i for i, name in enumerate(head)}
    out_rows, report, preview = [head], [], []
    for row in raw[1:]:
        cell = lambda k: row[col[k]] if col[k] < len(row) else ""  # noqa: E731
        if cell("entityType*") == "table" and cell("name*") in recs:
            row = row + [""] * (len(head) - len(row))
            rec = recs[cell("name*")]
            desc, skipped = compose(rec)
            if desc:
                row[col["description"]] = desc
            if a.with_properties:
                row[col["extension"]] = merge_extension(cell("extension"), properties_for(rec))
            report.append((cell("name*"), skipped))
            preview.append((cell("name*"), cell("displayName") or cell("name*"), desc))
        out_rows.append(row)
    out = Path(a.out or Path(a.export).with_name(Path(a.export).stem + "_enriched.csv"))
    with open(out, "w", encoding="utf-8", newline="") as fh:
        csv.writer(fh, lineterminator="\n").writerows(out_rows)
    page = out.with_name("descriptions_preview.html")
    page.write_text(
        "<!doctype html><meta charset=utf-8><title>GeoHub descriptions preview</title>"
        "<style>body{font:15px/1.55 Segoe UI,system-ui,sans-serif;max-width:880px;margin:30px auto;color:#1D2A35}"
        "h2{color:#0079A8;border-top:3px solid #009DD7;padding-top:14px;margin-top:40px}code{color:#55636F}"
        "li{margin:3px 0}</style><h1>GeoHub table descriptions</h1>"
        + "".join(f"<h2>{esc(t)}</h2><code>{esc(n)}</code>{d}" for n, t, d in preview), encoding="utf-8")
    pending = [(n, s) for n, s in report if s]
    print(f"Wrote {out} - {len(report)} table descriptions rebuilt; everything else unchanged.")
    print(f"Read them all in {page}")
    if a.with_properties:
        print("Custom properties included (the properties must exist in Collate: run create-properties first).")
    if pending:
        print(f"\n{len(pending)} table(s) still have values marked {CONFIRM}; those lines were left out:")
        for n, s in pending:
            print(f"  {n:18} {', '.join(s)}")


# --------------------------------------------------------------------- API (optional)
def api():
    import requests
    load_env()
    host = (os.environ.get("COLLATE_HOST") or "").rstrip("/")
    token = os.environ.get("COLLATE_TOKEN")
    if not host or not token:
        sys.exit("Set COLLATE_HOST and COLLATE_TOKEN (D:\\dbinfra\\collate\\.env).")
    s = requests.Session()
    s.headers["Authorization"] = f"Bearer {token}"
    return s, host + "/api/v1"


def cmd_push(a):
    import requests  # noqa: F401
    s, base = api()
    recs = records(a)
    schema = a.schema
    changed = 0
    for name, rec in sorted(recs.items()):
        fqn = f"{schema}.{name}"
        r = s.get(f"{base}/tables/name/{fqn}", params={"fields": "extension"}, timeout=60)
        if r.status_code == 404:
            print(f"  - {name}: not in Collate, skipped")
            continue
        r.raise_for_status()
        t = r.json()
        desc, skipped = compose(rec)
        ops = []
        if desc and desc != (t.get("description") or ""):
            ops.append({"op": "add", "path": "/description", "value": desc})
        if a.with_properties:
            ext = dict(t.get("extension") or {})
            new = properties_for(rec)
            for k in ("temporalStart", "temporalEnd"):          # date-cp values are plain strings
                if k in new:
                    new[k] = str(new[k])[:10]
            if "dataProvider" in new:
                new["provider"] = new["dataProvider"]
            if any(ext.get(k) != v for k, v in new.items()):
                ext.update(new)
                ops.append({"op": "add", "path": "/extension", "value": ext})
        if not ops:
            continue
        changed += 1
        print(f"  ~ {name}: " + ", ".join(o["path"][1:] for o in ops) + (f"  (left out: {', '.join(skipped)})" if skipped else ""))
        if a.apply:
            p = s.patch(f"{base}/tables/{t['id']}", data=json.dumps(ops),
                        headers={"Content-Type": "application/json-patch+json"}, timeout=60)
            if not p.ok:
                print(f"      FAILED {p.status_code}: {p.text[:200]}")
    print(("Updated" if a.apply else "Dry run:") + f" {changed} table(s)" +
          ("" if a.apply else " would change. Add --apply to write."))


def cmd_create_properties(a):
    s, base = api()
    t = s.get(f"{base}/metadata/types/name/table", params={"fields": "customProperties"}, timeout=60)
    t.raise_for_status()
    table_type = t.json()
    have = {p["name"] for p in table_type.get("customProperties") or []}
    types = {x["name"]: x["id"] for x in s.get(f"{base}/metadata/types", params={"category": "field", "limit": 100},
                                                timeout=60).json().get("data", [])}
    for name, ptype, desc in PROPERTIES:
        if name in have:
            print(f"  = {name} exists")
            continue
        if ptype not in types:
            print(f"  ! {name}: property type '{ptype}' not offered by this Collate version - add it in the UI")
            continue
        body = {"name": name, "description": desc, "propertyType": {"id": types[ptype], "type": "type"}}
        vocab = {"adminLevel": "adminLevel", "region": "region", "updateFrequency": "updateFrequency",
                 "fileFormat": "fileFormat", "productType": "productType", "geometryType": "geometryType"}
        if ptype == "enum":
            body["customPropertyConfig"] = {"config": {"values": VOCAB[vocab[name]], "multiSelect": False}}
        if ptype == "date-cp":
            body["customPropertyConfig"] = {"config": "yyyy-MM-dd"}
        print(f"  + {name} ({ptype})")
        if a.apply:
            r = s.put(f"{base}/metadata/types/{table_type['id']}", json=body, timeout=60)
            if not r.ok:
                print(f"      FAILED {r.status_code}: {r.text[:200]}")
    if not a.apply:
        print("Dry run. Add --apply to create them.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("workbook", help="write the review workbook")
    w.add_argument("--export", help="Collate schema export CSV (for display names)")
    w.add_argument("--out")
    for name in ("build", "push"):
        b = sub.add_parser(name)
        b.add_argument("--export", required=(name == "build"), help="Collate schema export CSV")
        b.add_argument("--workbook", default=str(WORKBOOK))
        b.add_argument("--with-properties", action="store_true", help="also write the custom properties")
        if name == "build":
            b.add_argument("--out")
        else:
            b.add_argument("--schema", default="rsa_gisdb.gisdb.public")
            b.add_argument("--apply", action="store_true")
    c = sub.add_parser("create-properties")
    c.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    {"workbook": cmd_workbook, "build": cmd_build, "push": cmd_push,
     "create-properties": cmd_create_properties}[a.cmd](a)


if __name__ == "__main__":
    main()
