"""Downloads as a ZIP with metadata or in a chosen format, building packages, and the mail status.
Moved from access_api.py."""
import mailer
import os
import requests
import secrets
import sys
import time
from fastapi import HTTPException, Query
from fastapi.responses import HTMLResponse, Response
from access_api import MAX_ROWS, app
from access_pg import note_issue
from access_store import find_token, load, log_use, token_covers
from access_catalogue import om_table, without_hidden
from access_geometry import data, fetch, read_geojson

LATE = ()


# ------------------------------------------------- dataset + metadata as one ZIP
# The "Download" button on the public portal. The ZIP holds (see dataset_package.py):
#     <name>.<geojson|csv>   the data in its own (built-in) format
#     <name>_metadata.json   catalogue metadata, machine-readable
#     README.md              a description of the dataset, its columns and how to open it
import dataset_package

# The names this section defines; access_api re-exports them (access_api.<name> works).
__all__ = (
    'dataset_package', 'builtin_format', 'download_zip', 'download_formats', 'download_as', '_page',
    '_package_request', '_build_one', '_mail_status', 'email_status',
)

builtin_format = dataset_package.builtin_format


@app.get("/data/{fqn}/download.zip")
def download_zip(fqn: str, token: str = Query(...)):
    """The dataset in its built-in format, its metadata (JSON) and a README.md, zipped."""
    db, req = find_token(token)
    token_covers(req, fqn)
    table = om_table(fqn)
    fmt, note = builtin_format(table), None
    if fmt == "geojson":
        try:
            feats, total = read_geojson(table, MAX_ROWS)
            body, file_name, records = dataset_package.build_zip(
                without_hidden(table), "geojson", features=feats, total=total, req=req, max_rows=MAX_ROWS)
        except HTTPException as e:
            if e.status_code not in (404, 503):
                raise
            # the geometry layer is not on this server yet: still give the attribute table
            fmt, note = "csv", f"Geometry was not available on the server ({e.detail}), so the table is CSV."
    if fmt == "csv":
        cols, rows, total = fetch(fqn, MAX_ROWS, 0)
        body, file_name, records = dataset_package.build_zip(
            without_hidden(table), "csv", cols=cols, rows=rows, total=total, req=req, note=note, max_rows=MAX_ROWS)
    log_use(db, req, f"/data/{fqn}/download.zip", records)
    return Response(body, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{file_name}"'})


# ------------------------------------------------- dataset in a format the visitor chooses
# The format drop-down on the portal's Download sub-tab. Same ZIP layout as above, with vector
# data as GeoJSON, Shapefile, CSV, KML/KMZ or GeoPackage, and raster data as GeoTIFF.
@app.get("/data/{fqn}/formats")
def download_formats(fqn: str, token: str = Query(...)):
    """The formats this dataset can be downloaded in (depends on vector / table / raster)."""
    _, req = find_token(token)
    token_covers(req, fqn)
    table = om_table(fqn)
    return {"kind": dataset_package.dataset_kind(table), "native": dataset_package.native_format(table),
            "formats": dataset_package.format_menu(table)}


@app.get("/data/{fqn}/download/{fmt}")
def download_as(fqn: str, fmt: str, token: str = Query(...)):
    """<name>_<fmt>.zip: the data in format fmt + <name>_metadata.json + README.md."""
    db, req = find_token(token)
    token_covers(req, fqn)
    fmt = fmt.lower().removesuffix(".zip")
    table = om_table(fqn)
    menu = {f["id"]: f for f in dataset_package.format_menu(table)}
    if fmt not in menu:
        raise HTTPException(400, f"Download not possible: {fmt} is not a format this portal delivers. "
                                 f"Choose one of: {', '.join(f['label'] for f in menu.values() if f['available'])}.")
    if not menu[fmt]["available"]:
        raise HTTPException(409, f"Download not possible (format conflict): {menu[fmt]['reason']} Available: "
                                 f"{', '.join(f['label'] for f in menu.values() if f['available'])}.")
    kind = dataset_package.dataset_kind(table)
    public = without_hidden(table)
    try:
        if kind == "raster":
            import data_package
            try:
                data = data_package.read_dataset(table)
            except data_package.PackageError as e:
                raise HTTPException(503, f"The image could not be read: {e}")
            if not data.get("raster"):
                raise HTTPException(503, "This dataset is tagged as an image, but no raster was found on the server.")
            body, file_name, records = dataset_package.build_export(public, "geotiff", raster=data["raster"], req=req,
                                                                    note=data["raster"].get("note"))
        elif kind == "vector":
            try:
                feats, total = read_geojson(table, MAX_ROWS)
            except HTTPException as e:
                if e.status_code not in (404, 503) or fmt not in ("csv", "xlsx", "json"):
                    # 503, not 404: a plain 404 tells the portal this route does not exist
                    raise HTTPException(503 if e.status_code == 404 else e.status_code,
                                        f"{e.detail} Try CSV for the attribute table.")
                cols, rows, total = fetch(fqn, MAX_ROWS, 0)       # attributes only
                body, file_name, records = dataset_package.build_export(
                    public, fmt, cols=cols, rows=rows, total=total, req=req, max_rows=MAX_ROWS,
                    note=f"Geometry was not available on the server ({e.detail}), so only the attributes are included.")
            else:
                body, file_name, records = dataset_package.build_export(
                    public, fmt, features=feats, total=total, req=req, max_rows=MAX_ROWS)
        else:
            cols, rows, total = fetch(fqn, MAX_ROWS, 0)
            body, file_name, records = dataset_package.build_export(
                public, fmt, cols=cols, rows=rows, total=total, req=req, max_rows=MAX_ROWS)
    except (ValueError, RuntimeError) as e:
        raise HTTPException(422, str(e))
    log_use(db, req, f"/data/{fqn}/download.zip", records)
    return Response(body, media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{file_name}"'})


def _page(title, text, status):
    return HTMLResponse(status_code=status, content=(
        '<div style="font-family:Segoe UI,Arial,sans-serif;max-width:560px;margin:60px auto;color:#1D2A35">'
        f'<div style="border-top:4px solid #009DD7;padding-top:16px"><h2>{title}</h2><p>{text}</p>'
        '<p style="color:#8A949E;font-size:13px">Rwanda Space Agency - Geospatial Data Portal</p></div></div>'))


def _package_request(token):
    """The approved data request behind a download link, or an HTML page explaining why not."""
    db = load()
    r = next((x for x in db["requests"] if x.get("token") and secrets.compare_digest(x["token"], token)), None)
    if not r or r.get("kind") != "package":
        return db, None, _page("Link not valid", "This download link is not valid or has been revoked. "
                               "If you think this is a mistake, reply to the approval email.", 403)
    if r["status"] != "approved":
        return db, None, _page("Access revoked", "Access to this data has been revoked.", 403)
    if r.get("expires") and r["expires"] < time.time():
        return db, None, _page("Link expired", "This download link has expired (access lasts 30 days). "
                               "You can request the data again on the Geospatial Data Portal.", 410)
    return db, r, None


def _build_one(r, fqn):
    """(filename, media, bytes, ok). Never raises: if the rows can't be read, the zip still
    holds metadata.json and a README (with the token) saying the data comes later; the
    real reason is printed in this window for the RSA team."""
    import data_package
    portal = (r.get("portalUrl") or "").rstrip("/")
    url = f"{portal}/datasets/{requests.utils.quote(fqn, safe='')}" if portal else (r.get("datasetUrl") or fqn)
    table = None
    try:
        table = om_table(fqn)
        name, media, blob = data_package.build(table, title=table.get("displayName") or table["name"],
                                               url=url, request=r)
        if (r.get("packageIssues") or {}).get(fqn):
            note_issue(r["id"], fqn, None)
        return name, media, blob, True
    except Exception as e:                       # PackageError, database refused / unreachable, OM down
        msg = str(e.detail) if isinstance(e, HTTPException) else str(e)
        if not isinstance(e, data_package.PackageError):
            msg = f"{type(e).__name__}: {msg}"
        print(f"[package] request {r.get('group') or r['id']} ({r.get('email')}) {fqn}: {msg}", file=sys.stderr)
        note_issue(r["id"], fqn, msg)
    title = (table or {}).get("displayName") or (table or {}).get("name") or fqn.split(".")[-1]
    try:
        name, media, blob = data_package.build_unavailable(table, title=title, url=url, request=r, fqn=fqn)
    except Exception as e:
        print(f"[package] metadata-only zip failed for {fqn}: {type(e).__name__}: {e}", file=sys.stderr)
        name, media = f"{data_package.safe_name(title)}_NOT_INCLUDED.txt", "text/plain"
        blob = (f"{title}\r\nThe data could not be prepared right now. Please try again later.\r\n").encode()
    return name, media, blob, False


_mail_status = {"at": 0, "text": ""}


@app.get("/access/email-status")
def email_status():
    """For GeoHub's Data requests page: are emails really going out? (checked at most once a minute)"""
    if time.time() - _mail_status["at"] > 60:
        _mail_status.update(at=time.time(), text=mailer.check() if mailer else "email: mailer.py missing")
    t = _mail_status["text"]
    return {"ok": t.startswith("email: ON"), "status": t,
            "sender": os.environ.get("SMTP_FROM") or os.environ.get("SMTP_USER") or None,
            "admins": mailer.admin_emails() if mailer else []}
