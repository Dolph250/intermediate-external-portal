"""Values as the public reads them.
Moved from dataset_package.py."""
import csv
import io
import os
import re
import time
from dataset_package import (
    FORMATS,
    GEOMETRY_TYPES,
    GEOM_NAMES,
    INTERNAL,
    PRIVATE,
    _EMAIL_RX,
    _INTERNAL_URL_RX,
    _PRIVATE_RX,
)

LATE = ()

# The names this section defines; dataset_package re-exports them (dataset_package.<name> works).
__all__ = (
    '_scrub', 'PUBLIC_TABLE_FIELDS', 'FIELD_LABEL', 'ALWAYS_SHOWN', 'NOT_AVAILABLE', 'DATE_KEYS',
    'FIELD_GROUP', 'FIELD_ORDER', 'PUBLIC_TABLE_PROPERTIES', 'source_label', 'public_properties',
    'CONFIRM_RX', 'INTERNAL_LINE_RX', 'text_with_lines', 'clean_value', '_as_date', 'key_label',
    'public_fields', 'labelled_properties', '_html_text', 'description_parts', 'attributes_csv',
    'is_geometry', 'builtin_format',
)


def _scrub(v):
    v = _INTERNAL_URL_RX.sub("", _EMAIL_RX.sub("", str(v)))
    return re.sub(r"[ \t]{2,}", " ", v).strip(" ,;")


# Table-level custom properties that may be published (allow-list; the same list as
# web/scripts/export-metadata.mjs and public_api.py): (key, display name, group), in display order.
# This is what "View More Metadata" shows and what a download's metadata (JSON / TXT / README)
# holds, under the display name, never the internal key (no "agol..." names for the public).
# Several keys can carry the same fact (an older or ArcGIS name): the first one with a value wins.
# Url, Item ID, Layer ID, Owner, Sharing, GH Catalogued / Updated By, Is Ready, licence, lineage
# and any property not listed here stay internal.
PUBLIC_TABLE_FIELDS = [
    ("adminLevel", "Spatial extent – Administrative level", "Coverage"),
    # Dates: when it was published, and the period the data describes (a dataset published in 2026 can
    # describe 2025). These three are always shown, "Not available" when the catalogue has no date.
    ("agolCreated", "Published", "Dates"),
    ("temporalStart", "Temporal extent – Start", "Dates"),
    ("temporalEnd", "Temporal extent – End", "Dates"),
    ("agolCredits", "Credits", "Use & licence"),
    ("agolKind", "Kind", "General"),
    ("agolExtent", "Spatial extent – Bounding box", "Coverage"),
    ("boundingBox", "Spatial extent – Bounding box", "Coverage"),
    ("agolGeometryType", "Geometry type", "Spatial"),
    ("geometryType", "Geometry type", "Spatial"),
    ("agolMetadataStandard", "Metadata Standard", "Quality & lineage"),
    ("agolModified", "Modified", "Quality & lineage"),
    ("agolRecordCount", "Record Count", "Spatial"),
    ("agolScale", "Scale", "Spatial"),
    ("agolSpatialReference", "Coordinate reference system", "Spatial"),
    ("crs", "Coordinate reference system", "Spatial"),
    ("agolSpatialResolution", "Spatial Resolution", "Spatial"),
    ("spatialResolution", "Spatial Resolution", "Spatial"),
    ("agolSummary", "Summary", "General"),
    ("agolTermsOfUse", "Terms Of Use", "Use & licence"),
    ("agolVisibleScale", "Visible Scale", "Spatial"),
    ("dataProvider", "Data Provider", "General"),
    ("dataqualityNotes", "Data quality notes", "Quality & lineage"),
    ("dataQualityNotes", "Data quality notes", "Quality & lineage"),
    ("qualityNotes", "Data quality notes", "Quality & lineage"),
    ("datasetVersion", "Version", "General"),
    ("methodology", "Methodology", "Quality & lineage"),
    ("region", "Spatial extent – Region", "Coverage"),
    ("productType", "Product type", "General"),
    ("updateFrequency", "Frequency", "General"),
    ("fileFormat", "Data format", "General"),
    ("featureType", "Feature Type", "General"),
]
FIELD_LABEL = {k: label for k, label, _ in PUBLIC_TABLE_FIELDS}
ALWAYS_SHOWN = ("agolCreated", "temporalStart", "temporalEnd")    # "Not available" when empty
NOT_AVAILABLE = "Not available"
DATE_KEYS = ("agolCreated", "agolModified", "temporalStart", "temporalEnd")
FIELD_GROUP = {k: group for k, _, group in PUBLIC_TABLE_FIELDS}
FIELD_ORDER = {k: i for i, (k, _, _) in enumerate(PUBLIC_TABLE_FIELDS)}
PUBLIC_TABLE_PROPERTIES = set(FIELD_LABEL) | {
    p.strip() for p in os.environ.get("PUBLIC_EXTRA_PROPERTIES", "").split(",") if p.strip()}


def source_label(service):
    """The source system as the public sees it: internal database names get the RSA name
    (rsadb -> RSA GeoHub). More pairs: set PUBLIC_SOURCE_NAMES=rsadb=RSA GeoHub;other=Other name"""
    name = (service or {}).get("displayName") or (service or {}).get("name")
    pairs = dict(p.split("=", 1) for p in os.environ.get("PUBLIC_SOURCE_NAMES", "rsadb=RSA GeoHub;RSA_GeoHub_Enterprise=RSA GeoHub Enterprise;geohub_enterprise=RSA GeoHub Enterprise").split(";") if "=" in p)
    pairs = {k.strip().lower(): v.strip() for k, v in pairs.items()}
    return pairs.get(str(name or "").lower(), name)

def public_properties(ext, allow_list=True):
    """Custom properties safe to hand out. allow_list (tables): only PUBLIC_TABLE_PROPERTIES;
    otherwise (columns): everything except people, accounts and internal flags. Lists flattened."""
    out = {}
    for k, v in (ext or {}).items():
        if allow_list and k not in PUBLIC_TABLE_PROPERTIES:
            continue
        if k in INTERNAL or k in PRIVATE or _PRIVATE_RX.search(k):
            continue
        if isinstance(v, list):
            v = ", ".join(str(x) for x in v)
        if isinstance(v, dict):                       # entity references etc.: show their name only
            v = v.get("displayName") or v.get("name") or ""
        if v in (None, ""):
            continue
        v = _scrub(v)
        if v:
            out[k] = v
    return out



# ---- values as the public reads them ------------------------------------------------------------
# working notes for the cataloguers ("[confirm]", "(... confirm with WASAC)") and the internal review
# verdict in quality notes (score, decision, failed checks) are not for the public
CONFIRM_RX = re.compile(r"\s*\[(confirm|to confirm|tbc|todo)[^\]]*\]", re.I)
INTERNAL_LINE_RX = re.compile(r"^\s*(\*\*)?(results|decision|review|scorecard)\b|provisional score|"
                              r"critical checks? failed|returned to provider|stays internal|decision:", re.I)


def text_with_lines(text):
    """HTML -> text that keeps its lines, **bold** and "- " bullets; internal review lines removed."""
    import html as _h
    t = str(text or "")
    t = re.sub(r"(?i)<\s*li[^>]*>", "\n- ", t)
    t = re.sub(r"(?i)<\s*(br\s*/?|/p|/div|/li|/h\d|/tr)\s*>", "\n", t)
    t = re.sub(r"(?i)<\s*/?\s*(strong|b)\s*>", "**", t)
    t = _h.unescape(re.sub(r"<[^>]+>", "", t))
    lines = [re.sub(r"[ \t]+", " ", x).strip() for x in t.splitlines()]
    lines = [x for x in lines if not INTERNAL_LINE_RX.search(x)]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


def clean_value(key, v, rich=True):
    """A custom property value ready for the public: no placeholders or cataloguer notes, dates as
    YYYY-MM-DD, counts with thousands separators. rich=False drops the **bold** marks (JSON / TXT)."""
    v = text_with_lines(v)
    if re.match(r"\s*\[(confirm|to confirm|tbc|todo)", v, re.I):   # placeholder still to be confirmed
        return ""
    v = re.sub(r"\s*\([^()]*\bconfirm\b[^()]*\)", "", v, flags=re.I)
    v = CONFIRM_RX.sub("", v).strip(" ;,")
    if key == "agolRecordCount" and v.replace(",", "").isdigit():
        v = f"{int(v.replace(',', '')):,}"
    if key in DATE_KEYS:
        v = _as_date(v, keep_time=(key == "agolModified"))
    return v if rich else v.replace("**", "")


def _as_date(v, keep_time=False):
    """A date as YYYY-MM-DD: from epoch (ms or s), MM/DD/YYYY (the catalogue's date fields) or ISO."""
    v = str(v or "").strip()
    try:
        if v.isdigit() and len(v) >= 10:
            return time.strftime("%Y-%m-%d", time.gmtime(int(v) / (1000 if len(v) >= 13 else 1)))
        m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})$", v)
        if m:
            return f"{m.group(3)}-{int(m.group(1)):02d}-{int(m.group(2)):02d}"
        m = re.match(r"^(\d{4}-\d{2}-\d{2})[T ]", v)
        if m and not keep_time:
            return m.group(1)
    except (ValueError, OverflowError, OSError):
        pass
    return v


def key_label(key):
    """Display name of a table property: the public list, else made from its name (agolFooBar -> Foo bar)."""
    if key in FIELD_LABEL:
        return FIELD_LABEL[key]
    k = re.sub(r"^(agol|geohub)(?=[A-Z])", "", key)
    k = re.sub(r"(?<=[a-z0-9])(?=[A-Z])|_", " ", k).strip()
    return k[:1].upper() + k[1:].lower() if k else key


def public_fields(ext, rich=True):
    """The table's public custom properties: [{key, label, group, value}] in display order, one per
    fact (the first of several keys with a value wins), labelled with the display name."""
    props = public_properties(ext)
    out, seen = [], set()
    for key, label, group in PUBLIC_TABLE_FIELDS:
        if label in seen or key not in props:
            continue
        v = clean_value(key, props[key], rich)
        if v:
            out.append({"key": key, "label": label, "group": group, "value": v})
            seen.add(label)
    for key in ALWAYS_SHOWN:                        # the dates: "Not available" rather than missing
        label = FIELD_LABEL[key]
        if label not in seen:
            pos = next((i for i, f in enumerate(out) if FIELD_ORDER.get(f["key"], 999) > FIELD_ORDER[key]), len(out))
            out.insert(pos, {"key": key, "label": label, "group": FIELD_GROUP[key], "value": NOT_AVAILABLE})
            seen.add(label)
    for key, v in props.items():                     # PUBLIC_EXTRA_PROPERTIES, if any were added
        if key not in FIELD_LABEL and key_label(key) not in seen:
            v = clean_value(key, v, rich)
            if v:
                out.append({"key": key, "label": key_label(key), "group": "Other", "value": v})
                seen.add(key_label(key))
    return out


def labelled_properties(ext):
    """{display name: value} for a download's metadata (plain text, no internal keys)."""
    return {f["label"]: f["value"] for f in public_fields(ext, rich=False)}


def _html_text(text):
    import html as _h
    t = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>|</h\d>", "\n", text or "")
    t = _h.unescape(re.sub(r"<[^>]+>", "", t))
    t = re.sub(r"[ \t]+", " ", t)
    return re.sub(r"\n\s*\n+", "\n", t).strip()


def description_parts(text):
    """(plain description, {label: value}) - the labelled lines of the RSA format
    ("Features covered: ...", "Data provider: ...") become a dictionary."""
    plain = _html_text(text)
    summary = {}
    for line in plain.split("\n"):
        m = re.match(r"^([A-Z][A-Za-z ,()/-]{2,40}):\s+(.+)$", line.strip())
        if m:
            summary[m.group(1).strip()] = m.group(2).strip()
    return plain, summary


def attributes_csv(meta):
    """<name>_attributes.csv: one row per attribute (column / band), for Excel."""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["attribute", "type", "description", "in the data file"])
    for c in meta.get("columns") or []:
        w.writerow([c.get("name"), c.get("type") or "", c.get("description") or "",
                    "yes" if c.get("inFile") is True else (c.get("inFile") or "no")])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


# ------------------------------------------------------------------ helpers
def is_geometry(col):
    return (col.get("dataType") or "").upper() in GEOMETRY_TYPES or col["name"].lower() in GEOM_NAMES


def builtin_format(table):
    """A catalogue property "format" (geojson|csv) wins; else geometry -> GeoJSON, table -> CSV."""
    ext = table.get("extension") or {}
    chosen = str(ext.get("format") or ext.get("fileFormat") or "").strip().lower().lstrip(".")
    if chosen in FORMATS:
        return chosen
    if ext.get("agolItemId") or any(is_geometry(c) for c in table.get("columns") or []):
        return "geojson"
    return "csv"
