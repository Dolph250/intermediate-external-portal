"""A dataset's internal status and access level, the public catalogue, and finding a dataset.
Moved from public_api.py."""
import access_api as access
import requests
import time
from fastapi import HTTPException
from portal_auth import current_user
from urllib.parse import unquote
from public_api import (
    CACHE_SECONDS,
    EXCLUDE_TAGS,
    GEOHUB_SERVICE_KEY,
    INTERNAL_CACHE_SECONDS,
    INTERNAL_CATALOGUE_URL,
    PUBLIC_SCHEMAS,
    REQUIRE_APPROVAL,
    source_label,
)
from public_names import public_ids
from public_catalogue import (
    _arcgis_not_public,
    _cache,
    _cache_lock,
    _internal,
    _internal_lock,
    _om,
    _plain,
    _provider,
    _summary,
    _theme,
    approved_public,
)

LATE = ()

# The names this section defines; public_api re-exports them (public_api.<name> works).
__all__ = (
    'internal_status', '_level_from_tags', 'access_info', 'publish_blocker', '_is_raster_ext', '_shape',
    'catalogue', '_load_catalogue', '_guard', '_viewer', '_granted', '_granted_rows', 'find',
)


def internal_status():
    """{fqn: row} from the internal catalogue's /explore (public status, classification tags, isReady),
    cached for INTERNAL_CACHE_SECONDS. None when not configured or not reachable (the last good copy
    is kept for 10 minutes, so a short outage changes nothing)."""
    if not INTERNAL_CATALOGUE_URL:
        return None
    with _internal_lock:
        if time.time() - _internal["at"] < INTERNAL_CACHE_SECONDS and _internal["rows"] is not None:
            return _internal["rows"]
    headers = {"Accept": "application/json"}
    if GEOHUB_SERVICE_KEY:
        headers["X-GeoHub-Service"] = GEOHUB_SERVICE_KEY
    try:
        r = requests.get(f"{INTERNAL_CATALOGUE_URL}/explore", params={"limit": 5000}, headers=headers, timeout=40)
        r.raise_for_status()
        rows = {x["fqn"]: x for x in (r.json().get("tables") or []) if x.get("fqn")}
        with _internal_lock:
            _internal.update(at=time.time(), rows=rows, error=None)
        return rows
    except Exception as e:                                # noqa: BLE001
        msg = f"{type(e).__name__}: {getattr(getattr(e, 'response', None), 'status_code', '') or e}"
        with _internal_lock:
            _internal["error"] = msg
            if _internal["rows"] is not None and time.time() - _internal["at"] < 600:
                return _internal["rows"]
        print("public_api: internal catalogue not reachable -", msg, "- using this portal's own rules")
        return None


def _level_from_tags(tags):
    """"Public" / "Internal" / ... from Data Classification.X or RSA_Access.X tag FQNs."""
    for x in tags or []:
        head, _, leaf = str(x).partition(".")
        if leaf and head.lower().replace(" ", "") in access.LEVEL_CLASSIFICATIONS:
            return leaf.rsplit(".", 1)[-1]
    return None


def access_info(t):
    """What the public page says about access: the classification and where the decision came from."""
    rows = internal_status()
    row = (rows or {}).get(t.get("fullyQualifiedName"))
    level = _level_from_tags([g.get("tagFQN") for g in t.get("tags") or []]) \
        or next((v.rsplit(".", 1)[-1] for _, v in access.level_properties(t.get("extension"))), None)
    return {"classification": level,
            "internalStatus": row.get("public") if row else None,
            "source": "GeoHub internal catalogue" if row else "catalogue tags and properties"}


def publish_blocker(t):
    """Why this table is NOT on the public portal (None = it is published). One rule for the
    list, the dataset page and every download. When the internal catalogue is reachable, its own
    verdict ("Public portal" in its Explore page) must be "Published" too."""
    rows = internal_status()
    if rows is not None:
        row = rows.get(t.get("fullyQualifiedName"))
        if row is None:
            return "not in the internal catalogue"
        if (row.get("public") or "Published") != "Published":
            return f"internal catalogue: {row['public']}"
    tags = {g.get("tagFQN") for g in t.get("tags") or []}
    if EXCLUDE_TAGS & tags:
        return "excluded tag"
    hidden = access.publicly_hidden(t)                    # Sensitive / Confidential / Internal ... or isReady = No
    if hidden:
        return hidden
    if REQUIRE_APPROVAL:
        return None if approved_public(t) else "not classified Public (no Public tag or Classification level)"
    return "GeoHub not public" if _arcgis_not_public(t) else None


def _is_raster_ext(t):
    """An image according to its ArcGIS properties (agolKind, agolGeometryType, /ImageServer URL)."""
    try:
        import data_package
        return data_package.ext_says_raster(t.get("extension"))
    except Exception:                                      # noqa: BLE001
        return False


def _shape(t):
    tags = [g["tagFQN"] for g in t.get("tags") or []]
    service = (t.get("service") or {})
    return {
        "fqn": t["fullyQualifiedName"], "name": t["name"],
        "title": t.get("displayName") or t["name"],
        "description": _plain(t.get("description")),
        "summary": _summary(t.get("description")),
        "theme": _theme(tags),
        # Whole-dataset data type from the "DataType" classification in Collate,
        # e.g. DataType.Point / Line / Polygon / Raster / Table. None if not tagged.
        "dataType": next((x.split(".", 1)[1] for x in tags if x.startswith("DataType.")),
                         "Raster" if _is_raster_ext(t) else None),
        "tags": [x for x in tags if not x.startswith(("Tier.", "Theme.", "DataType."))],
        "tier": next((x.split(".", 1)[1] for x in tags if x.startswith("Tier.")), None),
        "owners": [o.get("displayName") or o.get("name") for o in t.get("owners") or []],
        "source": source_label(service),
        "provider": _provider(t.get("extension")),
        "columns": len(t.get("columns") or []) - len(access.hidden_columns(t)),
        "updatedAt": t.get("updatedAt"),
        "restricted": any(x.startswith("Tier.Tier1") or x.endswith(".Sensitive") for x in tags),
        "arcgis": (service.get("name") or "").lower().startswith("arcgis") or bool((t.get("extension") or {}).get("agolItemId")),
        "_tags": tags,
    }


def catalogue():
    with _cache_lock:
        if time.time() - _cache["at"] < CACHE_SECONDS and _cache["rows"]:
            return _cache["rows"]
    try:
        rows = _load_catalogue()
    except HTTPException:
        with _cache_lock:
            if _cache["rows"]:                    # Collate down: keep serving the last good copy
                return _cache["rows"]
        raise
    with _cache_lock:
        _cache.update(at=time.time(), rows=rows)
    return rows


def _load_catalogue():
    rows = []
    for schema in (PUBLIC_SCHEMAS or [None]):
        after = None
        while True:
            params = {"limit": 200, "fields": "owners,tags,columns,extension"}
            if schema:
                params["databaseSchema"] = schema
            if after:
                params["after"] = after
            page = _om("tables", params)
            for t in page.get("data", []):
                row = _shape(t)
                # published only when classified Public internally, ready and without a hiding tag
                if publish_blocker(t) is None:
                    row["published"] = True              # the website trusts this server's verdict
                    rows.append(row)
            after = page.get("paging", {}).get("after")
            if not after:
                break
    return rows


def _guard(row, table):
    if row.get("granted"):                       # opened through the visitor's own approved access
        return
    """Collate is read again for every dataset page, so a dataset tagged Sensitive or set to
    isReady = No a moment ago disappears at once - from that page and, by dropping the cached
    list, from the home page and search too - instead of after the cache expires."""
    if publish_blocker(table) is not None:
        with _cache_lock:
            _cache["rows"] = [r for r in _cache["rows"] if r["fqn"] != row["fqn"]]
        raise HTTPException(404, "That dataset is not published on this portal.")


def _viewer(authorization="", session=""):
    """The signed-in visitor, or None (never an error: most visitors are anonymous)."""
    auth = authorization or (f"Bearer {session}" if session else "")
    if not auth:
        return None
    try:
        return current_user(auth)
    except HTTPException:
        return None


def _granted(u, fqn):
    """Has this visitor a live approved request (API token or data request) for this dataset?"""
    if not u:
        return False
    now = time.time()
    for r in access.load()["requests"]:
        if (r.get("email") or "").lower() != u["email"].lower() or r.get("status") != "approved" or not r.get("token"):
            continue
        if r.get("expires") and r["expires"] < now:
            continue
        if r.get("dataset") == fqn or fqn in (r.get("datasets") or []):
            return True
    return False


_granted_rows = {}


def find(fqn, authorization="", session=""):
    """A published dataset; or, for a visitor whose request for it was approved, a dataset that is
    not published on the portal (e.g. from GeoHub Enterprise): they can open its page, preview it,
    see it on the map and download it. Nobody else sees it."""
    fqn = public_ids.resolve(unquote(unquote(fqn)))
    for r in catalogue():
        if r["fqn"] == fqn:
            return r
    if _granted(_viewer(authorization, session), fqn):
        hit = _granted_rows.get(fqn)
        if not hit or time.time() - hit[0] > CACHE_SECONDS:
            try:
                t = _om(f"tables/name/{requests.utils.quote(fqn, safe='')}",
                        {"fields": "owners,tags,columns,extension"})
            except HTTPException:
                raise HTTPException(404, "That dataset could not be found in the catalogue.")
            # shown to this visitor like a published dataset: page, preview, map and download
            hit = (time.time(), {**_shape(t), "granted": True, "published": True})
            _granted_rows[fqn] = hit
        return hit[1]
    raise HTTPException(404, "That dataset is not published on this portal.")
