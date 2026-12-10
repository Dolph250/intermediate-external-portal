"""The catalogue (from Collate): what is public, cached details, and the ArcGIS sharing rule.
Moved from public_api.py."""
import access_api as access
import json
import os
import re
import requests
import threading
import time
from fastapi import HTTPException
from public_api import INTERNAL_CATALOGUE_URL, OM, OM_TOKEN, PUBLIC_SCHEMAS

# Defined further down public_api.py (or in a later section); public_api fills these in
# (see _wire there), so they are the same objects public_api itself uses.
LATE = ('internal_status', 'publish_blocker', 'stats')
internal_status = None
publish_blocker = None
stats = None


# ================================================================== catalogue (from Collate)
_cache = {"at": 0, "rows": []}
_cache_lock = threading.Lock()


from descriptions import (  # noqa: E402  text helpers, see descriptions.py
    _plain, _DESC_BLOCK, _desc_line, _desc_loose, _DESC_ITEM, _DESC_RULE, _DESC_KEY, _desc_tidy, _desc_blocks, _blocks, _summary,
)


def _om(path, params=None):
    try:
        r = requests.get(f"{OM}/{path.lstrip('/')}", params=params, timeout=40,
                         headers={"Authorization": f"Bearer {OM_TOKEN}"})
    except requests.RequestException:
        raise HTTPException(502, "The data catalogue is not reachable right now. Please try again shortly.")
    if r.status_code in (401, 403):
        raise HTTPException(502, "The data catalogue refused the portal's token (check OM_TOKEN).")
    if r.status_code == 404:
        raise HTTPException(404, "Not found in the catalogue.")
    r.raise_for_status()
    return r.json()


# Dataset pages read the table from the catalogue each time (so a dataset hidden internally
# disappears quickly). Visitors switch tabs and come back a lot, so the same read is kept for a
# short while: PUBLIC_DETAIL_CACHE_SECONDS (default 60, 0 = off).
DETAIL_CACHE_SECONDS = int(os.environ.get("PUBLIC_DETAIL_CACHE_SECONDS") or "60")
_om_recent = {}
_om_recent_lock = threading.Lock()


def _om_cached(path, params=None):
    if DETAIL_CACHE_SECONDS <= 0:
        return _om(path, params)
    key = (path, json.dumps(params or {}, sort_keys=True))
    with _om_recent_lock:
        hit = _om_recent.get(key)
        if hit and time.time() - hit[0] < DETAIL_CACHE_SECONDS:
            return hit[1]
    data = _om(path, params)
    with _om_recent_lock:
        if len(_om_recent) > 500:
            _om_recent.clear()
        _om_recent[key] = (time.time(), data)
    return data


from background import later as _later  # noqa: E402

# The names this section defines; public_api re-exports them (public_api.<name> works).
__all__ = (
    '_cache', '_cache_lock', '_desc_line', '_desc_loose', '_summary', '_desc_tidy', '_plain',
    '_DESC_RULE', '_DESC_ITEM', '_DESC_BLOCK', '_blocks', '_desc_blocks', '_DESC_KEY', '_om',
    'DETAIL_CACHE_SECONDS', '_om_recent', '_om_recent_lock', '_om_cached', '_later', '_theme',
    'META_GROUPS', '_CONFIRM_RX', '_DEFS', '_DEFS_LOCK', '_prop_defs', '_meta_label', '_GROUP_HINTS',
    '_meta_group', '_public_metadata', '_norm', '_without_description_repeats', 'publish_report',
    'metadata_report', '_HIDDEN_TAG_RX', '_PROFILE_KEYS', '_fmt_stat', '_glossary', '_column_detail',
    '_provider', 'REQUIRE_ARCGIS_PUBLIC', 'APPROVED_LABELS', 'approved_public', '_arcgis_not_public',
    '_internal', '_internal_lock',
)



def _theme(tags):
    for t in tags:
        if t.startswith("Theme."):
            return t.split(".", 1)[1]
    return "Other"


# "View More Metadata" shows ONLY the table-level custom properties in
# dataset_package.PUBLIC_TABLE_FIELDS (Spatial extent, Published, Credits, Kind, ...), under
# their display names. Column-level metadata is on each column's "Details".
META_GROUPS = ["General", "Dates", "Use & licence", "Coverage", "Spatial", "Quality & lineage", "Other"]
_CONFIRM_RX = access.dataset_package.CONFIRM_RX


# The custom property definitions in Collate (Settings > Custom Properties > Table / Column):
# their display name and description, so the public portal labels each property exactly as the
# internal catalogue does. Read once every 10 minutes; without them the labels above are used.
_DEFS = {"at": 0, "table": {}, "tableColumn": {}}
_DEFS_LOCK = threading.Lock()


def _prop_defs(entity="table"):
    with _DEFS_LOCK:
        if time.time() - _DEFS["at"] < 600:
            return _DEFS[entity]
    out = {}
    for name in ("table", "tableColumn"):
        try:
            props = _om(f"metadata/types/name/{name}", {"fields": "customProperties"}).get("customProperties") or []
        except Exception:                              # noqa: BLE001 - no definitions: fall back to our labels
            props = []
        out[name] = {p["name"]: {"label": (p.get("displayName") or "").strip(),
                                 "hint": _plain(p.get("description")), "order": i}
                     for i, p in enumerate(props) if p.get("name")}
    with _DEFS_LOCK:
        _DEFS.update(at=time.time(), **out)
        return _DEFS[entity]


def _meta_label(key, defs=None):
    d = (defs or {}).get(key) or {}
    if key not in access.dataset_package.FIELD_LABEL and d.get("label") and d["label"] != key:
        return d["label"]                                   # a column property: its display name in Collate
    return access.dataset_package.key_label(key)


_GROUP_HINTS = [("Coverage", r"extent|region|admin|bbox|bounding|coverage|temporal|period|start|end"),
                ("Spatial", r"crs|coordinate|reference ?system|geometry|resolution|scale|projection|epsg|record ?count"),
                ("Quality & lineage", r"method|lineage|quality|accuracy|validation|source ?imagery|standard|created|modified"),
                ("General", r"provider|summary|title|version|format|frequency|licen|terms|credit|keyword|tag|type|purpose|theme")]


def _meta_group(key, label):
    text = f"{re.sub(r'(?<=[a-z])(?=[A-Z])', ' ', key)} {label}".lower()
    return next((g for g, rx in _GROUP_HINTS if re.search(rx, text)), "Other")


def _public_metadata(ext, entity="table"):
    """[{key, label, value, group, hint}] for the Metadata tab.
    table: only the fields of dataset_package.PUBLIC_TABLE_FIELDS, by display name, in that order.
    column: every column property that is safe for the public (shown under the column's Details)."""
    D = access.dataset_package
    try:
        defs = _prop_defs(entity) if ext else {}
    except Exception:                                             # noqa: BLE001
        defs = {}
    if entity == "table":
        return [dict(f, hint=(defs.get(f["key"]) or {}).get("hint") or None) for f in D.public_fields(ext)]
    props = D.public_properties(ext, allow_list=False)
    out = [{"key": k, "label": _meta_label(k, defs), "value": D.clean_value(k, v),
            "group": None, "hint": (defs.get(k) or {}).get("hint") or None} for k, v in props.items()]
    for p in out:
        p["group"] = _meta_group(p["key"], p["label"])
    out = [p for p in out if p["value"]]
    out.sort(key=lambda p: ((defs.get(p["key"]) or {}).get("order", 999), p["label"]))
    return out


def _norm(text):
    t = re.sub(r"(?i)<\s*(/p|/div|/li|/h\d|br\s*/?|/td|/th)\s*>", " ", str(text or ""))
    t = _plain(t).lower().replace("\u2014", "-").replace("\u2013", "-")
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def _without_description_repeats(props, description):
    """Drop properties the dataset description already states (e.g. "Data provider: RURA" or a
    Methodology paragraph pasted in both places), so the Metadata tab never says a thing twice."""
    desc = _norm(description)
    if not desc:
        return props
    words = set(desc.split())
    out = []
    for p in props:
        v = _norm(p["value"])
        if not v:
            continue
        if len(v) >= 3 and f" {v} " in f" {desc} ":                 # the value appears word for word
            continue
        vw = v.split()
        if len(vw) >= 6 and sum(w in words for w in vw) / len(vw) >= 0.85:   # a long text mostly repeated
            continue
        out.append(p)
    return out


def publish_report(only_public=True):
    """Every dataset marked Public internally, and whether the portal shows it (and why not)."""
    lines, n_pub, n_hidden = [], 0, 0
    for schema in (PUBLIC_SCHEMAS or [None]):
        after = None
        while True:
            params = {"limit": 200, "fields": "tags,extension"}
            if schema:
                params["databaseSchema"] = schema
            if after:
                params["after"] = after
            page = _om("tables", params)
            for t in page.get("data", []):
                signals = access.public_signals(t)
                if only_public and not signals:
                    continue
                why = publish_blocker(t)
                if why is None:
                    n_pub += 1
                    lines.append(f"  PUBLISHED  {t['fullyQualifiedName']}")
                else:
                    n_hidden += 1
                    lines.append(f"  HIDDEN     {t['fullyQualifiedName']}\n             why: {why}"
                                 + (f"   (marked Public by: {', '.join(signals)})" if signals else ""))
            after = page.get("paging", {}).get("after")
            if not after:
                break
    rows = internal_status()
    src = (f"internal catalogue {INTERNAL_CATALOGUE_URL}" if rows is not None else
           f"this portal's own rules (internal catalogue {'not set' if not INTERNAL_CATALOGUE_URL else 'NOT REACHABLE: ' + str(_internal['error'])})")
    head = [f"Accessibility read from: {src}",
            f"Datasets marked Public internally: {n_pub + n_hidden}   published: {n_pub}   hidden: {n_hidden}",
            f"(sources read: {', '.join(PUBLIC_SCHEMAS) if PUBLIC_SCHEMAS else 'all'})", ""]
    return "\n".join(head + lines)


def metadata_report(fqn):
    """Every custom property of a dataset and whether the public portal shows it (for the
    "show-metadata" command, so a steward can see at once why something is or is not public)."""
    t = _om(f"tables/name/{requests.utils.quote(fqn, safe='')}", {"fields": "tags,extension,columns"})
    ext = t.get("extension") or {}
    shown = {p["key"]: p for p in _public_metadata(ext)}
    lines = [f"Dataset: {t.get('displayName') or t['name']}  ({fqn})",
             f"Public portal: {'PUBLISHED' if publish_blocker(t) is None else 'HIDDEN - ' + publish_blocker(t)}",
             f"Marked Public by: {', '.join(access.public_signals(t)) or 'nothing'}",
             f"Custom properties in the catalogue: {len(ext)}   shown publicly: {len(shown)}", ""]
    for k, v in ext.items():
        if k in shown:
            lines.append(f"  SHOWN   {shown[k]['label']}: {shown[k]['value'][:90]}")
        else:
            why = ("private / internal field" if k not in access.dataset_package.public_properties({k: v})
                   else "empty, placeholder or duplicate")
            lines.append(f"  hidden  {k}  ({why})")
    hide = access.hidden_columns(t)
    cols = t.get("columns") or []
    lines += ["", f"Columns: {len(cols)}   shared publicly: {len(cols) - len(hide)}   (PUBLIC_COLUMN_RULE={access.COLUMN_RULE})"]
    lines += [f"  {'SHARED ' if c['name'] not in hide else 'hidden '} {c['name']}" for c in cols]
    return "\n".join(lines)


# Column details for the Metadata tab: public tags, constraint, length, column custom
# properties and (for datasets that are not restricted) the profiler's summary statistics.
_HIDDEN_TAG_RX = re.compile(r"^(PII|Tier)\.|sensitive|internal|confidential|restricted", re.I)
_PROFILE_KEYS = [("valuesCount", "Values"), ("nullCount", "Empty values"), ("nullProportion", "Empty (share)"),
                 ("distinctCount", "Distinct values"), ("uniqueCount", "Unique values"),
                 ("min", "Minimum"), ("max", "Maximum"), ("mean", "Mean"),
                 ("minLength", "Shortest text"), ("maxLength", "Longest text")]


def _fmt_stat(key, v):
    if isinstance(v, bool) or v is None:
        return None
    if key == "nullProportion" and isinstance(v, (int, float)):
        return f"{v * 100:.1f}%"
    if isinstance(v, float):
        return f"{v:,.4f}".rstrip("0").rstrip(".")
    if isinstance(v, int):
        return f"{v:,}"
    return _plain(str(v))[:120] or None


def _glossary(entity):
    """Glossary terms on a table or column, with the description their tag label carries."""
    return [{"name": g.get("displayName") or g.get("name") or g["tagFQN"].rsplit(".", 1)[-1], "fqn": g["tagFQN"],
             "description": _CONFIRM_RX.sub("", _plain(g.get("description")))[:600]}
            for g in (entity or {}).get("tags") or [] if g.get("source") == "Glossary" and g.get("tagFQN")]


def _column_detail(c, restricted=False):
    tags = [g.get("tagFQN", "") for g in c.get("tags") or [] if g.get("source") != "Glossary"]
    out = {
        "name": c["name"],
        "displayName": c.get("displayName") if c.get("displayName") not in (None, "", c["name"]) else None,
        "type": c.get("dataTypeDisplay") or c.get("dataType"),
        "description": _plain(c.get("description")),
        "constraint": (c.get("constraint") or "").replace("_", " ").title() or None,
        "dataLength": c.get("dataLength") if (c.get("dataLength") or 0) > 1 else None,
        "tags": list(dict.fromkeys(t.rsplit(".", 1)[-1] for t in tags if t and not _HIDDEN_TAG_RX.search(t))),
        "glossary": _glossary(c),
        "properties": _public_metadata(c.get("extension"), "tableColumn"),
    }
    prof = c.get("profile") or {}
    stats = []
    for k, label in _PROFILE_KEYS:
        if restricted and k in ("min", "max", "mean"):            # no values from restricted data
            continue
        v = _fmt_stat(k, prof.get(k))
        if v is not None:
            stats.append({"label": label, "value": v})
    out["stats"] = stats
    return out


def _provider(ext):
    """The institution that supplies the data: the dataProvider custom property (framework),
    else the older provider property. Not the owner - that is who is accountable inside RSA."""
    for key in ("dataProvider", "provider"):
        v = (ext or {}).get(key)
        if isinstance(v, list):
            v = v[0] if v else None
        if v and _plain(str(v)):
            return _plain(str(v))
    return None


# GeoHub layers are published only when they are ALSO shared with Everyone on GeoHub, or classified
# Public in the catalogue (besides isReady = Yes and no hiding classification). PUBLIC_REQUIRE_ARCGIS_PUBLIC lists the ArcGIS
# organisations this applies to (default geohub; "disa,geohub" for both; empty to switch off).
REQUIRE_ARCGIS_PUBLIC = {s.strip().lower() for s in os.environ.get(
    "PUBLIC_REQUIRE_ARCGIS_PUBLIC", "geohub").split(",") if s.strip()}


# A data steward's explicit decision overrides the GeoHub sharing: a dataset classified
# Data Classification.Public (any classification's tag named in PUBLIC_APPROVED_LABELS) and set
# isReady = Yes is published even when the GeoHub item is shared with the organisation only.
APPROVED_LABELS = {s.strip().lower() for s in os.environ.get("PUBLIC_APPROVED_LABELS", "Public").split(",") if s.strip()}


def approved_public(t):
    """Marked Public in the internal catalogue: a classification tag (Data Classification.Public,
    RSA_Access.Public ...) or an access-level custom property ("Classification level" = Public)."""
    return bool(access.public_signals(t))


def _arcgis_not_public(t):
    ext = t.get("extension") or {}
    if not REQUIRE_ARCGIS_PUBLIC or not (ext.get("agolItemId") or ext.get("agolUrl")) or approved_public(t):
        return False
    try:
        import arcgis_sources
        if arcgis_sources.for_table(t).key not in REQUIRE_ARCGIS_PUBLIC:
            return False
    except Exception:                                      # noqa: BLE001
        return False
    v = ext.get("agolSharing")
    v = (v[0] if v else "") if isinstance(v, list) else (v or "")
    return str(v).lower() != "public"


_internal = {"at": 0, "rows": None, "error": None}
_internal_lock = threading.Lock()
