"""Map pages and rasters, top statistics, accounts (public_accounts.py), the shared data-request queue and the map guard.
Moved from public_api.py."""
import access_api as access
import hashlib
import json
import os
import re
import secrets
import sys
import threading
import time
from fastapi import Body, HTTPException, Header, Request
from portal_auth import current_user
from portal_db import query
from public_api import ACCESS_DAYS, AUTO_APPROVE, VIEW_WINDOW, app, mailer
from public_catalogue import _later, _om
from public_status import _guard, catalogue, find
from public_usage import (
    MAP_FIELDS,
    MAP_PAGE_MAX,
    NON_ATTRIBUTE_TYPES,
    _counts,
    _page_cache,
    _page_lock,
    _with_stats,
)

LATE = ()


PAGE_CACHE_SECONDS = int(os.environ.get("PUBLIC_MAP_PAGE_CACHE_SECONDS") or "600")


@app.get("/datasets/{fqn}/map/page")
def map_page(fqn: str, request: Request, after: str = "", limit: int = 10000,
             authorization: str = Header(default=""), session: str = ""):
    """{type: FeatureCollection, features, numberMatched (all features, when known), next (pass it
    as ?after= for the following page, null on the last page), fields}"""
    import gzip
    row = find(fqn, authorization, session)
    if row["restricted"] and not row.get("granted"):
        raise HTTPException(403, "The map is not shown for restricted datasets.")
    table = access.om_table(row["fqn"])
    _guard(row, table)
    if access.dataset_package.is_raster(table):
        raise HTTPException(409, "This dataset is an image; it has no features.")
    mr = sys.modules.get("map_routes")
    if mr is None:
        raise HTTPException(404, "Map pages are not available on this server; use /map.")
    limit = max(1, min(limit, MAP_PAGE_MAX))
    hidden = set(access.hidden_columns(table))
    fields = [c["name"] for c in table.get("columns") or []
              if (c.get("dataType") or "").upper() not in NON_ATTRIBUTE_TYPES
              and c["name"].lower() not in access.GEOM_NAMES and c["name"] not in hidden][:MAP_FIELDS]
    key = (row["fqn"], after, limit, tuple(fields))
    with _page_lock:
        hit = _page_cache.get(key)
    if hit and time.time() - hit[0] < PAGE_CACHE_SECONDS:
        gz = hit[1]
    else:
        res = mr.map_features_page(request, row["fqn"], after=after, limit=limit)
        body = res.body
        if (res.headers.get("content-encoding") or "") == "gzip":
            body = gzip.decompress(body)
        page = json.loads(body)
        keep = set(fields)
        feats = []
        for f in page.get("features") or []:
            if not f.get("geometry"):
                continue
            props = f.get("properties") or {}
            feats.append({"type": "Feature", "geometry": f["geometry"],
                          "properties": {k: v for k, v in props.items() if k in keep}})
        out = {"type": "FeatureCollection", "features": feats, "fields": fields,
               "numberMatched": page.get("numberMatched"), "next": page.get("next")}
        gz = gzip.compress(json.dumps(out, separators=(",", ":")).encode(), 5)
        with _page_lock:
            if len(_page_cache) > 40:
                _page_cache.pop(next(iter(_page_cache)))
            _page_cache[key] = (time.time(), gz)
    from fastapi.responses import Response
    if "gzip" in (request.headers.get("accept-encoding") or ""):
        return Response(gz, media_type="application/json",
                        headers={"Content-Encoding": "gzip", "Cache-Control": "private, max-age=300"})
    return Response(gzip.decompress(gz), media_type="application/json",
                    headers={"Cache-Control": "private, max-age=300"})


_raster_cache = {}
_raster_lock = threading.Lock()
RASTER_CACHE_SECONDS = int(os.environ.get("RASTER_PREVIEW_CACHE_SECONDS", "3600"))


@app.get("/datasets/{fqn}/raster")
def raster_layer(fqn: str, authorization: str = Header(default=""), session: str = ""):
    """A light GeoTIFF (at most RASTER_PREVIEW_MAX_PX on its longest side, original pixel values,
    all bands) of an image dataset. The portal map reads it in the browser, like ArcGIS Pro reads
    a .tif: bands, colour stretch and pixel values on click. The full image is the signed-in download."""
    import data_package
    from fastapi.responses import Response
    row = find(fqn, authorization, session)
    if row["restricted"] and not row.get("granted"):
        raise HTTPException(403, "The map is not shown for restricted datasets.")
    table = access.om_table(row["fqn"])
    _guard(row, table)
    if not access.dataset_package.is_raster(table):
        raise HTTPException(404, "This dataset is not an image; its features are at /map.")
    with _raster_lock:
        hit = _raster_cache.get(row["fqn"])
    if not hit or time.time() - hit[0] > RASTER_CACHE_SECONDS:
        try:
            blob = data_package.raster_preview(table)
        except data_package.PackageError as e:
            raise HTTPException(503, f"The image could not be prepared for the map: {e}")
        hit = (time.time(), blob)
        with _raster_lock:
            if len(_raster_cache) >= 6:
                _raster_cache.pop(next(iter(_raster_cache)))
            _raster_cache[row["fqn"]] = hit
    name = row["fqn"].split(".")[-1]
    return Response(hit[1], media_type="image/tiff",
                    headers={"Content-Disposition": f'inline; filename="{name}_preview.tif"',
                             "Cache-Control": "public, max-age=600"})


@app.get("/stats/top")
def stats_top(n: int = 10):
    """The most viewed and the most downloaded published datasets (for the internal dashboard's
    charts). Only published datasets, and only the figures their cards already show."""
    n = max(1, min(int(n or 10), 30))
    rows = _with_stats(catalogue())
    pick = lambda key: [{"fqn": r["fqn"], "title": r["title"], "theme": r["theme"],
                         "views": r["views"], "downloads": r["downloads"]}
                        for r in sorted(rows, key=lambda r: (-r[key], r["title"])) if r[key] > 0][:n]
    return {"viewed": pick("views"), "downloaded": pick("downloads"),
            "totals": {"datasets": len(rows), "views": sum(r["views"] for r in rows),
                       "downloads": sum(r["downloads"] for r in rows)},
            "at": time.strftime("%Y-%m-%d %H:%M")}


@app.post("/datasets/{fqn}/view")
def view(fqn: str, payload: dict = Body(default={}), x_forwarded_for: str = Header(default=""),
         authorization: str = Header(default="")):
    row = find(fqn, authorization)
    # every visit counts (or one per visitor per PUBLIC_VIEW_WINDOW seconds, if set)
    bucket = int(time.time() // VIEW_WINDOW) if VIEW_WINDOW > 0 else secrets.token_hex(8)
    visitor = hashlib.sha256((str(payload.get("visitor") or "") + "|" + (x_forwarded_for or "") +
                              f"|{bucket}").encode()).hexdigest()[:24]
    try:
        query("INSERT INTO dataset_views (fqn, visitor) VALUES (%s, %s) ON CONFLICT DO NOTHING",
              (row["fqn"], visitor))
    except HTTPException:
        pass                                   # counting must never break the page
    return {"views": _counts("dataset_views", row["fqn"])}


@app.post("/datasets/{fqn}/share")
def share(fqn: str, payload: dict = Body(default={}), authorization: str = Header(default="")):
    row = find(fqn, authorization)
    platform = str(payload.get("platform") or "link")[:20]
    try:
        query("INSERT INTO dataset_shares (fqn, platform) VALUES (%s, %s)", (row["fqn"], platform))
    except HTTPException:
        pass
    return {"shares": _counts("dataset_shares", row["fqn"])}


# ================================================================== accounts  (public_accounts.py)
import public_accounts  # noqa: E402
from public_accounts import (  # noqa: E402,F401  - the same names stay available here
    _fails, SIGNUP_CODE_DIGITS, SIGNUP_CODE_MINUTES, SIGNUP_RESEND_SECONDS, SIGNUP_MAX_TRIES, SIGNUP_MAX_SENDS, _signup_form, _code_hash,
    _send_code, _new_code, _pending_info, signup, signup_resend, signup_verify, login, me,
    change_password, RESET_MINUTES, _reset_asks, _portal_url, _pw_fingerprint, make_reset_token, read_reset_token, _mask,
    forgot_password, check_reset_link, reset_password,
)

# The names this section defines; public_api re-exports them (public_api.<name> works).
__all__ = (
    'PAGE_CACHE_SECONDS', 'map_page', '_raster_cache', '_raster_lock', 'RASTER_CACHE_SECONDS',
    'raster_layer', 'stats_top', 'view', 'share', 'public_accounts', '_fails', '_new_code',
    '_send_code', '_pw_fingerprint', 'me', 'SIGNUP_CODE_MINUTES', 'signup_verify', 'forgot_password',
    'SIGNUP_CODE_DIGITS', 'login', 'RESET_MINUTES', '_reset_asks', 'check_reset_link',
    'SIGNUP_MAX_SENDS', '_portal_url', 'change_password', 'read_reset_token', '_pending_info',
    '_code_hash', '_signup_form', 'signup_resend', 'make_reset_token', 'reset_password', 'signup',
    'SIGNUP_MAX_TRIES', '_mask', 'SIGNUP_RESEND_SECONDS', 'request_access', 'EMAIL_RE',
    'MAX_DATASETS_PER_REQUEST', 'data_request', 'my_access', '_seen', '_map_guard', '_CatalogueShim',
)
app.include_router(public_accounts.router)


# ================================================================== data access (shared queue)
@app.post("/access/request")
def request_access(payload: dict = Body(...), authorization: str = Header(default="")):
    u = current_user(authorization)
    row = find(payload.get("fqn") or "")
    usage = payload.get("usageType") or "NON_COMMERCIAL"
    purposes = payload.get("purposes") or []
    if usage not in access.USAGE:
        raise HTTPException(400, "Choose commercial or non-commercial use.")
    if not purposes or set(purposes) - access.PURPOSES:
        raise HTTPException(400, "Choose at least one purpose.")
    if payload.get("acceptedTerms") is not True:          # ticked "I accept the terms of use"
        raise HTTPException(400, "Please accept the Terms of use and data disclaimer to continue.")
    db_ = access.load()
    if any(r["dataset"] == row["fqn"] and r["email"].lower() == u["email"].lower()
           and r.get("source") == "public"                 # an internal request is another portal's
           and r["status"] in ("pending", "approved") for r in db_["requests"]):
        raise HTTPException(409, "You already have a request for this dataset. See your profile.")
    entry = {
        "id": secrets.token_hex(6), "dataset": row["fqn"], "datasetTitle": row["title"],
        "name": f'{u["first_name"]} {u["last_name"]}', "email": u["email"], "phone": u["phone"],
        "organisation": u["organisation"] or "—", "usageType": usage, "purposes": purposes,
        "note": (payload.get("note") or "").strip()[:1000], "restricted": row["restricted"],
        "owners": row["owners"], "status": "pending", "requested": time.strftime("%Y-%m-%d %H:%M"),
        "token": None, "expires": None, "source": "public", "publicUserId": u["id"],
        # the email's buttons open this dataset on the portal; images get GeoTIFF links
        "portalUrl": (os.environ.get("PUBLIC_PORTAL_URL") or payload.get("portalUrl") or "").rstrip("/"),
        "dataKinds": {row["fqn"]: "raster" if row.get("dataType") == "Raster" else "other"},
        # proof of acceptance: which version of the terms, and when
        "termsAccepted": {"version": str(payload.get("termsVersion") or "")[:20], "at": time.strftime("%Y-%m-%d %H:%M")},
    }
    auto = AUTO_APPROVE and not entry["restricted"]
    if auto:                                     # public portal: approved at once, still revocable
        entry.update(status="approved", token=secrets.token_urlsafe(24), autoApproved=True,
                     approvedBy="Automatic (public portal)", approved=time.strftime("%Y-%m-%d %H:%M"),
                     expires=time.time() + ACCESS_DAYS * 86400 if ACCESS_DAYS else None)
    db_["requests"].insert(0, entry)
    access.save(db_)
    if mailer:
        _later(mailer.approved, dict(entry), ACCESS_DAYS, automatic=True) if auto else _later(mailer.request_received, dict(entry))
        emailed = {"sent": None, "queued": True}
    else:
        emailed = None
    return {"id": entry["id"], "status": entry["status"], "restricted": entry["restricted"],
            "token": entry["token"], "expires": entry["expires"], "emailed": emailed}


EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_DATASETS_PER_REQUEST = 10


@app.post("/data-requests")
def data_request(payload: dict = Body(...), authorization: str = Header(default="")):
    """One request = one entry in the Data access queue. The visitor describes the data in
    words; the admin chooses which catalogued dataset(s) to send when approving."""
    u = current_user(authorization)
    f = {k: (payload.get(k) or "").strip() for k in
         ("firstName", "lastName", "email", "phone", "institution", "institutionEmail", "dataRequested", "reason")}
    for k, label in (("firstName", "First name"), ("lastName", "Last name"), ("email", "Email"),
                     ("phone", "Phone"), ("institution", "Institution name"),
                     ("institutionEmail", "Institution email"), ("dataRequested", "What data you are asking for"),
                     ("reason", "Description")):
        if not f[k]:
            raise HTTPException(400, f"{label} is required.")
    if not EMAIL_RE.match(f["email"]) or not EMAIL_RE.match(f["institutionEmail"]):
        raise HTTPException(400, "Enter valid email addresses.")
    if not re.fullmatch(r"\+?\d{9,15}", re.sub(r"[\s-]", "", f["phone"])):
        raise HTTPException(400, "Enter a valid phone number, e.g. +250 788 123 456.")
    if len(f["reason"]) < 20:
        raise HTTPException(400, "Describe in a few sentences why you need the data (at least 20 characters).")
    # Optional: the dataset page the visitor came from (the admin can change it when approving).
    fqns = [find(x)["fqn"] for x in (payload.get("datasets") or [])[:MAX_DATASETS_PER_REQUEST]]
    rows = [find(x) for x in fqns]
    portal = (os.environ.get("PUBLIC_PORTAL_URL") or payload.get("portalUrl") or "").rstrip("/")

    ref = secrets.token_hex(4).upper()
    entry = {
        "id": secrets.token_hex(6), "group": ref, "kind": "package", "source": "public",
        "dataRequested": f["dataRequested"][:1000],
        "datasets": fqns, "dataset": fqns[0] if fqns else "",
        "datasetTitle": ", ".join(r["title"] for r in rows) or f["dataRequested"][:120],
        "portalUrl": portal,
        "name": f'{f["firstName"]} {f["lastName"]}', "firstName": f["firstName"], "lastName": f["lastName"],
        "email": u["email"],                        # the signed-in account; the link goes only there
        "contactEmail": f["email"], "phone": f["phone"],
        "organisation": f["institution"][:200], "institutionEmail": f["institutionEmail"],
        "usageType": "DATA_REQUEST", "purposes": [],
        "note": f"What data: {f['dataRequested'][:1000]}\n\nReason: {f['reason'][:2000]}",
        "reason": f["reason"][:2000],
        "restricted": any(r["restricted"] for r in rows), "owners": sorted({o for r in rows for o in r["owners"]}),
        "status": "pending", "requested": time.strftime("%Y-%m-%d %H:%M"), "token": None, "expires": None,
        "publicUserId": u["id"],
    }
    db_ = access.load()
    db_["requests"].insert(0, entry)
    access.save(db_)
    emailed = None
    if mailer:
        _later(mailer.package_requested, [dict(entry)])
        emailed = {"sent": None, "queued": True}
    return {"reference": ref, "status": "pending", "dataRequested": entry["dataRequested"], "emailed": emailed}


@app.get("/me/access")
def my_access(authorization: str = Header(default="")):
    u = current_user(authorization)
    now = time.time()
    rows = []
    for r in access.load()["requests"]:
        if (r.get("email") or "").lower() != u["email"].lower():
            continue
        # only requests made on this portal: the same email may also request on the internal GeoHub
        if r.get("source") != "public" and r.get("publicUserId") != u.get("id"):
            continue
        expired = r.get("status") == "approved" and r.get("expires") and r["expires"] < now
        live = r.get("status") == "approved" and not expired and r.get("token")
        package = r.get("kind") == "package"
        base = os.environ.get("ACCESS_PUBLIC_URL", "").rstrip("/")
        fqns = (r.get("datasets") or ([r["dataset"]] if r.get("dataset") else [])) if package else []
        titles = r.get("datasetTitles") or []
        rows.append({"id": r["id"], "dataset": r["dataset"], "datasetTitle": r.get("datasetTitle"),
                     "dataRequested": r.get("dataRequested"),
                     "decisionReason": r.get("decisionReason") or r.get("declineReason"),
                     "kind": "package" if package else "api", "reference": r.get("group"),
                     "status": "expired" if expired else r["status"], "requested": r.get("requested"),
                     "approved": r.get("approved"), "expires": r.get("expires"),
                     # The same token opens the downloads and the data API (/data/<dataset>).
                     "token": r.get("token") if live else None,
                     "downloadUrl": f'{base}/package/{r["token"]}' if live and package else None,
                     "datasets": [{"fqn": f, "title": titles[i] if i < len(titles) else f.split(".")[-1],
                                   "downloadUrl": f'{base}/package/{r["token"]}/{i + 1}'}
                                  for i, f in enumerate(fqns)] if live else []})
    return {"requests": rows, "publicUrl": os.environ.get("ACCESS_PUBLIC_URL", "").rstrip("/")}



# ================================================================== map (same as the internal portal)
# "Visualize" of images uses the internal portal's map code (map_routes.py): what the dataset is
# (/geo/map/info: vector, raster or table, its bands), and the image itself as 256 px tiles
# (/geo/map/tile) or one picture (/geo/map/image, PostGIS rasters). Only these three routes are
# public, and only for a dataset the visitor may see: published (not restricted), or given to them.
# Features keep coming from /datasets/{fqn}/map, which leaves Sensitive columns out.
_seen = {}                                       # (session, fqn) -> (time, allowed)


def _map_guard(request: Request, authorization: str = Header(default="")):
    fqn = request.query_params.get("fqn") or ""
    session = request.query_params.get("session") or ""
    key = (authorization or session, fqn)
    hit = _seen.get(key)
    if hit and time.time() - hit[0] < 60:          # tiles come by the dozen: decide once a minute
        if not hit[1]:
            raise HTTPException(404, "That dataset is not published on this portal.")
        return
    try:
        row = find(fqn, authorization, session)
        ok = not row["restricted"] or bool(row.get("granted"))
    except HTTPException:
        ok = False
    if len(_seen) > 5000:
        _seen.clear()
    _seen[key] = (time.time(), ok)
    if not ok:
        raise HTTPException(404, "That dataset is not published on this portal.")


class _CatalogueShim:
    """What map_routes.py needs from the catalogue API, done with this server's Collate access."""
    @staticmethod
    def om(path, **params):
        return _om(path.lstrip("/"), params or None)
