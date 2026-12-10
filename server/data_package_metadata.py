"""Metadata: reading ArcGIS items and the Excel sheet.
Moved from data_package.py."""
import datetime as _dt
import io
import re
from data_package import INSTITUTION, MAX_ROWS, PORTAL
from data_package_values import PackageError, _plain, _strip_html

LATE = ()

# The names this section defines; data_package re-exports them (data_package.<name> works).
__all__ = (
    '_read_agol', '_from_features', '_public_props', '_public_meta', 'metadata_text', 'build_metadata',
    'build_xlsx',
)


def _read_agol(A, table):
    import requests
    import arcgis_sources
    try:
        src, token, url = arcgis_sources.open_layer(table)
    except (arcgis_sources.SignInError, LookupError) as e:
        raise PackageError(str(e))
    feats, offset = [], 0
    while len(feats) < MAX_ROWS:
        page = requests.get(f"{url}/query", timeout=120, headers=arcgis_sources.headers(src), params={
            "where": "1=1", "outFields": "*", "returnGeometry": "true", "outSR": 4326,
            "resultOffset": offset, "resultRecordCount": 2000, "f": "geojson", "token": token}).json()
        if page.get("error"):
            raise PackageError(f"{src.label}: {page['error'].get('message')}")
        batch = page.get("features") or []
        feats += batch
        offset += len(batch)
        if not batch or not (page.get("exceededTransferLimit") or page.get("properties", {}).get("exceededTransferLimit")):
            break
    return _from_features(feats[:MAX_ROWS])


def _from_features(feats):
    cols = []
    for f in feats[:500]:
        cols += [k for k in (f.get("properties") or {}) if k not in cols]
    rows = [[_plain((f.get("properties") or {}).get(c)) for c in cols] for f in feats]
    geoms = [f.get("geometry") for f in feats]
    return {"columns": cols, "rows": rows,
            "geometries": geoms if any(geoms) else None}


# ------------------------------------------------------------------ metadata
def _public_props(ext):
    import dataset_package
    return dataset_package.labelled_properties(ext)


def _public_meta(meta):
    """The metadata as written to metadata.json / metadata.txt / Excel: no internal keys."""
    return {k: v for k, v in meta.items() if not k.startswith("_")}


def metadata_text(meta):
    """metadata.txt: the metadata as plain text, every field under its display name."""
    rule = "-" * 60
    out = [meta["title"], "=" * min(max(len(meta["title"]), 20), 80), ""]
    for label, k in (("Description", "description"), ("Theme", "theme"), ("Data type", "dataType"),
                     ("Tags", "tags"), ("Owners", "owners"), ("Publisher", "publisher"),
                     ("Last updated", "lastUpdated"), ("Dataset page", "datasetUrl"), ("Data format", "dataFormat")):
        v = meta.get(k)
        if k == "theme" and "Theme" in (meta.get("properties") or {}):
            continue                                          # the Theme property says it
        if isinstance(v, list):
            v = ", ".join(map(str, v))
        if v:
            out.append(f"{label}: {v}")
    if meta.get("properties"):
        out += ["", "PROPERTIES", rule]
        for label, v in meta["properties"].items():
            v = str(v).strip()
            out.append(f"{label}:" + (f"\n{v}" if "\n" in v or len(v) > 70 else f" {v}"))
    if meta.get("columns"):
        out += ["", "COLUMNS", rule]
        for i, c in enumerate(meta["columns"], 1):
            out.append(f"{i}. {c['name']} ({c.get('type') or '-'})" + (f": {c['description']}" if c.get("description") else ""))
    if meta.get("access"):
        out += ["", "ACCESS", rule]
        for k, v in meta["access"].items():
            if v:
                out.append(f"{re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', k).capitalize()}: {v}")
    out += ["", "HOW TO CITE", rule, meta.get("citation") or ""]
    return "\n".join(out) + "\n"


def build_metadata(table, *, title, url, request=None):
    """Everything the catalogue knows about the dataset, plus how to cite it."""
    tags = [t.get("tagFQN", "") for t in table.get("tags") or []]
    now = _dt.date.today()
    updated = table.get("updatedAt")
    year = _dt.datetime.fromtimestamp(updated / 1000).year if updated else now.year
    data_type = next((t.split(".", 1)[1] for t in tags if t.startswith("DataType.")), None)
    label = {"Point": "Geospatial data set; point features", "Line": "Geospatial data set; line features",
             "Polygon": "Geospatial data set; polygon features", "Raster": "Raster data set"}.get(data_type, "Data set")
    service = table.get("service") or {}
    meta = {
        "title": title,
        "name": table.get("name"),
        "description": _strip_html(table.get("description")),
        "theme": next((t.split(".", 1)[1] for t in tags if t.startswith("Theme.")), "Other"),
        "dataType": data_type,
        "tier": next((t.split(".", 1)[1] for t in tags if t.startswith("Tier.")), None),
        "tags": [t for t in tags if not t.startswith(("Theme.", "Tier.", "DataType."))],
        "owners": [o.get("displayName") or o.get("name") for o in table.get("owners") or []],
        "lastUpdated": _dt.datetime.fromtimestamp(updated / 1000).isoformat(timespec="seconds") if updated else None,
        "columns": [{"name": c.get("name"), "type": c.get("dataTypeDisplay") or c.get("dataType"),
                     "description": _strip_html(c.get("description"))} for c in table.get("columns") or []],
        # only the public custom properties, under their display names (dataset_package.PUBLIC_TABLE_FIELDS)
        "properties": _public_props(table.get("extension")),
        "publisher": INSTITUTION,
        "portal": PORTAL,
        "datasetUrl": url,
        "citation": (f"{INSTITUTION}. ({year}). {title} [{label}]. {PORTAL}. "
                     f"Retrieved {now.strftime('%B')} {now.day}, {now.year}, from {url}"),
        "packagedAt": _dt.datetime.now().isoformat(timespec="seconds"),
    }
    meta["_fqn"] = table.get("fullyQualifiedName")        # for the API links in README only, never written out
    if request:
        meta["access"] = {
            "reference": request.get("group") or request.get("id"),
            "grantedTo": request.get("name"),
            "institution": request.get("organisation"),
            "validUntil": (_dt.datetime.fromtimestamp(request["expires"]).date().isoformat()
                           if request.get("expires") else None),
            "terms": "Cite the source. Do not redistribute without permission from the Rwanda Space Agency.",
        }
    return meta


# ------------------------------------------------------------------ Excel
def build_xlsx(data, meta):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = Workbook()
    ws = wb.active
    ws.title = "Data"
    head = Font(bold=True, color="FFFFFF")
    fill = PatternFill("solid", fgColor="0B3C5D")
    ws.append(data["columns"])
    for c in ws[1]:
        c.font, c.fill = head, fill
    for r in data["rows"]:
        ws.append([v[:32000] if isinstance(v, str) else v for v in r])
    ws.freeze_panes = "A2"
    for i, col in enumerate(data["columns"], 1):
        ws.column_dimensions[get_column_letter(i)].width = min(max(len(str(col)) + 4, 12), 40)

    m = wb.create_sheet("Metadata")
    m.column_dimensions["A"].width = 22
    m.column_dimensions["B"].width = 90
    m.append(["Field", "Value"])
    for c in m[1]:
        c.font, c.fill = head, fill
    simple = {k: v for k, v in meta.items() if k not in ("columns", "properties", "access") and not k.startswith("_")}
    simple["rowCount"] = len(data["rows"])
    for k, v in simple.items():
        m.append([k, ", ".join(map(str, v)) if isinstance(v, list) else ("" if v is None else str(v))])
    for k, v in (meta.get("properties") or {}).items():          # display names, never internal keys
        m.append([k, str(v)])
    for k, v in (meta.get("access") or {}).items():
        m.append([f"access: {k}", "" if v is None else str(v)])
    m.append([])
    m.append(["Column", "Type", "Description"])
    for c in m[m.max_row]:
        c.font, c.fill = head, fill
    m.column_dimensions["C"].width = 70
    for c in meta.get("columns") or []:
        m.append([c["name"], c["type"], c["description"]])
    for row in m.iter_rows(min_col=2, max_col=3):
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
