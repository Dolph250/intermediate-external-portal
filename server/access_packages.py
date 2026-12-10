"""Packages sent by e-mail, declining, a person's own access, dataset stats, health and mail tests.
Moved from access_api.py."""
import io
import json
import mailer
import os
import sys
import time
from fastapi import Body, HTTPException, Request
from fastapi.responses import Response
from access_api import app
from access_store import STATS, load, log_use, save, store_label
from access_requests import data_kinds
from access_geometry import data
from access_downloads import _build_one, _package_request, _page

LATE = ()

# The names this section defines; access_api re-exports them (access_api.<name> works).
__all__ = (
    'package_one', 'package', 'decline', 'my_access', 'dataset_stats', 'health', 'mail_test', 'resend',
)


@app.get("/package/{token}/{n}")
def package_one(token: str, n: int):
    """One dataset of an approved data request (the approval email has one link per dataset):
    a zip with the data (Excel for tables; GeoJSON + Shapefile for map layers), metadata.json
    and README.md with the API token."""
    db, r, refused = _package_request(token)
    if refused:
        return refused
    fqns = r.get("datasets") or ([r["dataset"]] if r.get("dataset") else [])
    if not 1 <= n <= len(fqns):
        return _page("Not found", "This request has no such dataset.", 404)
    name, media, blob, ok = _build_one(r, fqns[n - 1])
    if ok:
        log_use(db, dict(r, dataset=fqns[n - 1]), "/package", 0)
    return Response(blob, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.get("/package/{token}")
def package(token: str):
    """Everything in an approved data request: one zip holding each dataset's zip. A dataset
    whose rows can't be read is still there (metadata + note), and NOT_INCLUDED.txt lists it."""
    import zipfile
    db, r, refused = _package_request(token)
    if refused:
        return refused
    fqns = r.get("datasets") or ([r["dataset"]] if r.get("dataset") else [])
    if not fqns:
        return _page("Nothing to download", "No dataset is attached to this request yet.", 404)
    files = [(fqn, *_build_one(r, fqn)) for fqn in fqns]
    for fqn, _, _, _, ok in files:
        if ok:
            log_use(db, dict(r, dataset=fqn), "/package", 0)
    if len(files) == 1:
        _, name, media, blob, _ = files[0]
        return Response(blob, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"'})
    buf = io.BytesIO()
    missing = []
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
        used = set()
        for fqn, fname, _, data, ok in files:
            base, dot, ext = fname.rpartition(".")
            k, out = 2, fname
            while out in used:                   # two tables with the same name in different schemas
                out, k = f"{base}_{k}.{ext}" if dot else f"{fname}_{k}", k + 1
            used.add(out)
            zf.writestr(out, data)
            if not ok:
                missing.append(f"  - {fqn.split('.')[-1]}  ({out}: metadata and API token only)")
        if missing:
            zf.writestr("NOT_INCLUDED.txt", "\r\n".join([
                "These datasets could not be read from their source when this file was made.",
                "Their metadata and your API token are included; the RSA team has been told.",
                "Download again later from the same link, or from My data access on the portal.", "",
                *missing]))
    name = f"RSA_data_{r.get('group') or r['id']}.zip"
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.post("/access/requests/{rid}/decline")
def decline(rid: str, body: dict = Body(default={})):
    """Refuse a pending request. {reason (required), declinedBy}; the reason is saved with
    the request and sent to the requester."""
    reason = (body.get("reason") or "").strip()[:2000]
    if len(reason) < 5:
        raise HTTPException(400, "Write the reason for declining this request (it is saved and emailed).")
    db = load()
    for r in db["requests"]:
        if r["id"] == rid:
            if r["status"] != "pending":
                raise HTTPException(409, f"This request is {r['status']}; only pending requests can be declined.")
            r["status"] = "declined"
            r["declined"] = time.strftime("%Y-%m-%d %H:%M")
            r["declinedBy"] = body.get("declinedBy", "GeoHub")
            r["declineReason"] = reason
            r["decision"], r["decisionReason"] = "declined", reason
            r["decidedBy"], r["decidedAt"] = r["declinedBy"], r["declined"]
            save(db)
            mailed = mailer.declined(r)
            print(f"[access] declined {rid} ({r['email']}): email {'sent' if (mailed or {}).get('sent') else 'NOT sent'}",
                  file=sys.stderr)
            return {"declined": rid, "emailed": mailed}
    raise HTTPException(404, "No such request.")


@app.get("/access/mine")
def my_access(request: Request):
    """The signed-in person's own requests, with their token once approved.
    Matched on the email of the portal account that is signed in."""
    try:
        import auth_api                      # same server: reuse its session check
    except ImportError:
        raise HTTPException(503, "Sign-in service not available on this server.")
    who = auth_api.session_from_environ({
        "HTTP_X_GEOHUB_SESSION": request.headers.get("x-geohub-session") or "",
        "HTTP_COOKIE": request.headers.get("cookie") or "",
        "QUERY_STRING": request.url.query or "",
    })
    if not who:
        raise HTTPException(401, "Sign in to see your data access.")
    now = time.time()
    mine = []
    for r in load()["requests"]:
        if (r.get("email") or "").strip().lower() != who["email"].lower():
            continue
        if r.get("source") == "public":           # made on the public portal: listed there, not here
            continue
        expired = r.get("status") == "approved" and r.get("expires") and r["expires"] < now
        mine.append({
            "id": r["id"], "dataset": r["dataset"], "datasetTitle": r.get("datasetTitle") or r["dataset"],
            "status": "expired" if expired else r.get("status"),
            "requested": r.get("requested"), "approved": r.get("approved"),
            "approvedBy": r.get("approvedBy"), "expires": r.get("expires"),
            "usageType": r.get("usageType"), "purposes": r.get("purposes") or [],
            "restricted": r.get("restricted", False),
            "token": r.get("token") if r.get("status") == "approved" and not expired else None,
        })
    return {"email": who["email"], "requests": mine,
            "publicUrl": os.environ.get("ACCESS_PUBLIC_URL", "").rstrip("/")}


@app.get("/stats")
def dataset_stats():
    """Per-dataset download totals (used by the public portal)."""
    try:
        return json.loads(STATS.read_text(encoding="utf-8")) if STATS.exists() else {}
    except ValueError:
        return {}


@app.get("/health")
def health():
    db = load()
    return {"ok": True, "requests": len(db["requests"]),
            "pending": sum(1 for r in db["requests"] if r["status"] == "pending"),
            "store": store_label()}


@app.post("/access/mail/test")
def mail_test(body: dict = Body(...)):
    """Send one test email, to check the SMTP settings."""
    return mailer.send(body["to"], "GeoHub: test email",
                       "If you can read this, GeoHub can send email.")


@app.post("/access/requests/{rid}/resend")
def resend(rid: str):
    """Email an approved request its token again, or a pending one its receipt."""
    for r in load()["requests"]:
        if r["id"] == rid:
            if r["status"] == "approved" and r.get("token"):
                if not r.get("dataKinds"):          # requests approved before images had their own links
                    r = dict(r, dataKinds=data_kinds(r.get("datasets") or ([r["dataset"]] if r.get("dataset") else [])))
                if r.get("kind") == "package":
                    return {"emailed": mailer.package_approved(r, None)}
                return {"emailed": mailer.approved(r, None)}
            if r["status"] == "pending":
                return {"emailed": mailer.request_received(r)}
            raise HTTPException(409, f"This request is {r['status']}; nothing to send.")
    raise HTTPException(404, "No such request.")
