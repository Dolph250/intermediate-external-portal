"""Requests: ask, list, approve, revoke and the usage log.
Moved from access_api.py."""
import mailer
import secrets
import sys
import time
import uuid
from fastapi import Body, HTTPException
from access_api import PACKAGE_DAYS, PURPOSES, USAGE, app
from access_store import load, save
from access_catalogue import om_table, restricted

# Defined further down access_api.py (or in a later section); access_api fills these in
# (see _wire there), so they are the same objects access_api itself uses.
LATE = ('dataset_package', 'threading')
dataset_package = None
threading = None

# The names this section defines; access_api re-exports them (access_api.<name> works).
__all__ = (
    'request_access', 'list_requests', 'data_kinds', 'approve', 'revoke', 'usage_log',
)


# --------------------------------------------------------------- requests
@app.post("/access/request")
def request_access(body: dict = Body(...)):
    for field in ("dataset", "name", "email", "organisation", "usageType", "purposes"):
        if not body.get(field):
            raise HTTPException(400, f"{field} is required.")
    if body["usageType"] not in USAGE:
        raise HTTPException(400, f"usageType must be one of {sorted(USAGE)}.")
    bad = set(body["purposes"]) - PURPOSES
    if bad:
        raise HTTPException(400, f"Unknown purposes: {sorted(bad)}.")

    table = om_table(body["dataset"])
    db = load()
    entry = {
        "id": uuid.uuid4().hex[:12],
        "dataset": body["dataset"],
        "datasetTitle": table.get("displayName") or table["name"],
        "name": body["name"], "email": body["email"],
        "organisation": body["organisation"],
        "usageType": body["usageType"], "purposes": body["purposes"],
        "note": body.get("note", ""),
        # where the request came from: the internal GeoHub (staff) or the public portal
        "source": body.get("source") if body.get("source") in ("internal", "public") else "internal",
        "phone": (body.get("phone") or "").strip(),
        "restricted": restricted(table),
        "owners": [o.get("displayName") or o.get("name") for o in (table.get("owners") or [])],
        "status": "pending",
        "requested": time.strftime("%Y-%m-%d %H:%M"),
        "token": None, "expires": None,
    }
    db["requests"].insert(0, entry)
    save(db)
    # the receipt and the admin alert go out in the background (a slow mail server must not keep
    # the person waiting; the window gives up after 30 s)
    threading.Thread(target=mailer.request_received, args=(dict(entry),), daemon=True).start()
    entry_mail = {"sent": None, "queued": True}
    return {"id": entry["id"], "status": "pending",
            "message": "Request recorded. A GeoHub member will review it; you will "
                       "receive a token by email once it is approved.",
            "restricted": entry["restricted"], "emailed": entry_mail}


@app.get("/access/requests")
def list_requests(status: str = None):
    db = load()
    rows = [dict(r, token=("issued" if r.get("token") else None)) for r in db["requests"]]
    if status:
        rows = [r for r in rows if r["status"] == status]
    return {"requests": rows, "pending": sum(1 for r in db["requests"] if r["status"] == "pending")}


def data_kinds(fqns):
    """{fqn: "raster" | "other"}: the emails show image (GeoTIFF) links for an image."""
    out = {}
    for f in fqns:
        try:
            out[f] = "raster" if dataset_package.is_raster(om_table(f)) else "other"
        except Exception:                        # OM down: the email just shows the usual links
            out[f] = "other"
    return out


@app.post("/access/requests/{rid}/approve")
def approve(rid: str, body: dict = Body(default={})):
    db = load()
    for r in db["requests"]:
        if r["id"] == rid:
            if r["status"] == "approved":
                return {"token": r["token"], "already": True}
            reason = (body.get("reason") or "").strip()[:2000]
            if r.get("kind") == "package" and len(reason) < 5:
                raise HTTPException(400, "Write the reason for approving this request (it is saved with the request).")
            if r.get("kind") == "package":
                # The visitor described the data in words; the approver says which dataset(s) to send:
                #   POST /access/requests/<id>/approve  {"datasets": ["rsa_gisdb.gisdb.public.power_mv_rw", ...]}
                chosen = body.get("datasets") or r.get("datasets") or ([r["dataset"]] if r.get("dataset") else [])
                if isinstance(chosen, str):
                    chosen = [x.strip() for x in chosen.split(",") if x.strip()]
                if not chosen:
                    raise HTTPException(400, "Choose which catalogued dataset(s) to send for this request "
                                             f"(they asked for: {r.get('dataRequested') or '-'}).")
                tables = [om_table(x) for x in dict.fromkeys(chosen)]
                r["datasets"] = [x["fullyQualifiedName"] for x in tables]
                r["dataset"] = r["datasets"][0]
                r["datasetTitles"] = [x.get("displayName") or x["name"] for x in tables]
                r["datasetTitle"] = ", ".join(r["datasetTitles"])
            r["token"] = secrets.token_urlsafe(24)
            r["status"] = "approved"
            r["approvedBy"] = body.get("approvedBy", "GeoHub")
            r["approved"] = time.strftime("%Y-%m-%d %H:%M")
            r["decision"], r["decisionReason"] = "approved", reason
            r["decidedBy"], r["decidedAt"] = r["approvedBy"], r["approved"]
            days = int(body.get("days", 90))
            if r.get("kind") == "package":
                days = PACKAGE_DAYS                      # data requests always last 30 days
            r["expires"] = time.time() + days * 86400 if days else None
            r["dataKinds"] = data_kinds(r.get("datasets") or ([r["dataset"]] if r.get("dataset") else []))
            save(db)
            mailed = mailer.package_approved(r, days) if r.get("kind") == "package" else mailer.approved(r, days)
            print(f"[access] approved {rid} ({r['email']}): email {'sent' if (mailed or {}).get('sent') else 'NOT sent'}",
                  file=sys.stderr)
            return {"token": r["token"], "emailed": mailed, "expires_in_days": days, "email": r["email"],
                    "message": "Send this token to the requester. It is shown once here, "
                               "but stays in the request store."}
    raise HTTPException(404, "No such request.")


@app.post("/access/requests/{rid}/revoke")
def revoke(rid: str, body: dict = Body(default={})):
    """Stop an approved request's links/token. {reason, revokedBy}; the reason is saved
    and, for data requests, included in the email."""
    db = load()
    for r in db["requests"]:
        if r["id"] == rid:
            r["status"] = "revoked"
            r["token"] = None
            r["revoked"] = time.strftime("%Y-%m-%d %H:%M")
            r["revokedBy"] = body.get("revokedBy", "GeoHub")
            r["revokeReason"] = (body.get("reason") or "").strip()[:2000]
            r["decision"] = "revoked"
            if r["revokeReason"]:
                r["decisionReason"] = r["revokeReason"]
            r["decidedBy"], r["decidedAt"] = r["revokedBy"], r["revoked"]
            save(db)
            mailed = mailer.package_revoked(r) if r.get("kind") == "package" else mailer.revoked(r)
            print(f"[access] revoked {rid} ({r['email']}): email {'sent' if (mailed or {}).get('sent') else 'NOT sent'}",
                  file=sys.stderr)
            return {"revoked": rid, "emailed": mailed}
    raise HTTPException(404, "No such request.")


@app.get("/access/log")
def usage_log(limit: int = 100):
    return {"log": load()["log"][-limit:][::-1]}
