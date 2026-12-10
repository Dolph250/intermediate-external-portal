"""The catalogue as Data access sees it: ready / hidden datasets, levels, and sensitive columns kept out of downloads.
Moved from access_api.py."""
import os
import re
import requests
from fastapi import HTTPException
from access_api import OM, OM_TOKEN

LATE = ()

# The names this section defines; access_api re-exports them (access_api.<name> works).
__all__ = (
    'SENSITIVE_TAGS', 'HIDDEN_LABELS', 'is_sensitive_tag', 'hidden_label', 'READY_PROPERTY',
    'NOT_READY', 'is_ready', 'LEVEL_PROPERTY_RX', 'level_properties', '_leaf', 'public_signals',
    'hiding_signal', 'is_sensitive_table', 'publicly_hidden', 'COLUMN_RULE', 'APPROVED_LABELS',
    'LEVEL_CLASSIFICATIONS', '_class_tags', '_is_public_tag', '_is_level_tag', 'column_is_public',
    'hidden_columns', 'without_hidden', 'drop_columns', 'om_table', 'restricted',
)


# ------------------------------------------------------------- catalogue
# ------------------------------------------------------------------ sensitive columns
# A column tagged PII.Sensitive (or any <classification>.Sensitive, or a tag listed in
# PUBLIC_EXCLUDE_TAGS) never leaves this service: not in rows, CSV, GeoJSON, zip, data
# packages, map pop-ups or the public portal's preview. GeoHub staff still see it in GeoHub.
SENSITIVE_TAGS = {t.strip() for t in os.environ.get("PUBLIC_EXCLUDE_TAGS", "PII.Sensitive").split(",") if t.strip()}


# Classification labels that keep a dataset - or a column - off the public portal, by the
# tag's own name in any classification: PII.Sensitive, DataClassification.Confidential, ...
HIDDEN_LABELS = {t.strip().lower() for t in os.environ.get(
    "PUBLIC_HIDDEN_LABELS", "Sensitive,Classified,Confidential,Restricted,Internal").split(",") if t.strip()}


def is_sensitive_tag(fqn):
    return bool(fqn) and (fqn in SENSITIVE_TAGS or fqn.rsplit(".", 1)[-1].lower() in HIDDEN_LABELS)


def hidden_label(tags):
    """The first hiding label among tag FQNs or tag-label dicts (e.g. "Confidential"), else None."""
    for t in tags or []:
        fqn = t.get("tagFQN", "") if isinstance(t, dict) else str(t)
        if is_sensitive_tag(fqn):
            return fqn.rsplit(".", 1)[-1]
    return None


# "isReady" custom property: a dataset is published only when it is ready. Not filled in
# counts as ready (the default is Yes); No / False / 0 keeps it off the public portal.
READY_PROPERTY = os.environ.get("READY_PROPERTY", "isReady")
NOT_READY = {"no", "false", "0", "n", "not ready", "notready", "draft"}


def is_ready(ext):
    v = (ext or {}).get(READY_PROPERTY)
    if isinstance(v, list):
        v = v[0] if v else None
    if v is None or v == "":
        return True
    if isinstance(v, bool):
        return v
    return str(v).strip().lower() not in NOT_READY


# A dataset's (or column's) access level can also be a custom property, e.g. "Classification level"
# = Public / Internal / Confidential. Property names matching PUBLIC_LEVEL_PROPERTY_RX count.
LEVEL_PROPERTY_RX = re.compile(os.environ.get(
    "PUBLIC_LEVEL_PROPERTY_RX", r"classif|access.?level|sensitiv|security.?level|confidential"), re.I)


def level_properties(ext):
    """[(property, value)] of the access-level custom properties that are filled in."""
    out = []
    for k, v in (ext or {}).items():
        if k == READY_PROPERTY or not LEVEL_PROPERTY_RX.search(k):
            continue
        if isinstance(v, list):
            v = v[0] if v else None
        if isinstance(v, dict):
            v = v.get("name") or v.get("displayName")
        if v not in (None, "") and str(v).strip():
            out.append((k, str(v).strip()))
    return out


def _leaf(value):
    return str(value or "").rsplit(".", 1)[-1].strip().lower()


def public_signals(entity):
    """Where the dataset / column is marked Public: tag FQNs and "property = value"."""
    approved = {x.strip().lower() for x in os.environ.get("PUBLIC_APPROVED_LABELS", "Public").split(",") if x.strip()}
    out = [g.get("tagFQN") for g in (entity or {}).get("tags") or []
           if (g.get("source") or "Classification") == "Classification" and _leaf(g.get("tagFQN")) in approved]
    out += [f"{k} = {v}" for k, v in level_properties((entity or {}).get("extension")) if _leaf(v) in approved]
    return out


def hiding_signal(entity):
    """The first thing that keeps it private: a hiding tag (Internal, Confidential ...) or an access-level
    property with such a value. A hiding signal always wins over a Public one."""
    label = hidden_label((entity or {}).get("tags"))
    if label:
        tag = next((g.get("tagFQN") for g in entity.get("tags") or [] if _leaf(g.get("tagFQN")) == label.lower()), label)
        return f"tagged {tag}"
    for k, v in level_properties((entity or {}).get("extension")):
        if _leaf(v) in HIDDEN_LABELS:
            return f"{k} = {v}"
    return None


def is_sensitive_table(table):
    """The whole dataset carries a hiding label (Sensitive, Classified, Confidential, Restricted)."""
    return any(is_sensitive_tag(g.get("tagFQN", "")) for g in (table or {}).get("tags") or [])


def publicly_hidden(table):
    """Why a dataset must never appear on the public portal, or None when it may."""
    why = hiding_signal(table)
    if why:
        return why
    if not is_ready((table or {}).get("extension")):
        return "not ready"
    return None


# Which columns may leave RSA (public portal pages, previews, maps, downloads, API tokens).
#   PUBLIC_COLUMN_RULE=strict  (default) only columns classified Public themselves are shared
#   PUBLIC_COLUMN_RULE=inherit a column without its own classification follows the dataset's
#                              (Public dataset -> shared); a column classified anything else is not
#   PUBLIC_COLUMN_RULE=off     the old rule: every column except Sensitive / Confidential / ... ones
# "Classified Public" = a Classification tag whose name is in PUBLIC_APPROVED_LABELS (default Public),
# e.g. Data Classification.Public or RSA_Access.Public. A hiding label always wins.
COLUMN_RULE = os.environ.get("PUBLIC_COLUMN_RULE", "strict").strip().lower()
APPROVED_LABELS = {x.strip().lower() for x in os.environ.get("PUBLIC_APPROVED_LABELS", "Public").split(",") if x.strip()}
LEVEL_CLASSIFICATIONS = {x.strip().lower().replace(" ", "") for x in os.environ.get(
    "PUBLIC_LEVEL_CLASSIFICATIONS", "Data Classification,RSA_Access").split(",") if x.strip()}


def _class_tags(tags):
    return [t for t in tags or [] if (t.get("source") or "Classification") == "Classification"]


def _is_public_tag(t):
    return (t.get("tagFQN") or "").rsplit(".", 1)[-1].lower() in APPROVED_LABELS


def _is_level_tag(t):
    """A tag that sets an access level (Data Classification.X, RSA_Access.X), not a theme or a type."""
    fqn = t.get("tagFQN") or ""
    return "." in fqn and fqn.split(".", 1)[0].lower().replace(" ", "") in LEVEL_CLASSIFICATIONS


def column_is_public(column, table=None):
    if hiding_signal(column):
        return False                                    # Sensitive / Confidential / Internal ... never
    if COLUMN_RULE == "off":
        return True
    if public_signals(column):
        return True                                     # classified Public itself (tag or property)
    own_level = any(_is_level_tag(t) for t in _class_tags(column.get("tags"))) \
        or level_properties(column.get("extension"))
    if COLUMN_RULE == "inherit" and not own_level:
        return bool(public_signals(table)) and not hiding_signal(table)
    return False


def hidden_columns(table):
    """Names of the table's columns that must not leave RSA (see PUBLIC_COLUMN_RULE)."""
    return {c["name"] for c in (table or {}).get("columns") or [] if not column_is_public(c, table)}


def without_hidden(table):
    """The table entity without its Sensitive columns (for metadata files and READMEs)."""
    hide = hidden_columns(table)
    if not hide:
        return table
    return dict(table, columns=[c for c in table.get("columns") or [] if c["name"] not in hide])


def drop_columns(cols, rows, hide):
    if not hide:
        return cols, rows
    keep = [i for i, c in enumerate(cols) if c not in hide]
    return [cols[i] for i in keep], [[r[i] for i in keep] for r in rows]


def om_table(fqn):
    r = requests.get(f"{OM}/tables/name/{fqn}", timeout=30,
                     headers={"Authorization": f"Bearer {OM_TOKEN}"},
                     params={"fields": "columns,owners,extension,tags"})
    if r.status_code == 404:
        raise HTTPException(404, f"{fqn} is not in the catalogue.")
    r.raise_for_status()
    return r.json()


def restricted(table):
    """Tier1 layers and anything tagged Sensitive need a named approval, never
    a blanket one. The approver sees this flag on the request."""
    tags = [t.get("tagFQN", "") for t in (table.get("tags") or [])]
    return any(t.startswith("Tier.Tier1") or t.endswith(".Sensitive") for t in tags)
