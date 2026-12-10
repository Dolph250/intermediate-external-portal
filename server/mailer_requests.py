"""The e-mails about data requests (public portal).
Moved from mailer.py."""
import html
import os
import time
from mailer_send import (
    _admin_alert,
    _button,
    _cfg,
    _code_example,
    _dataset_buttons,
    _solid_button,
    _wrap,
    admin_emails,
    dataset_links,
    is_public,
    is_raster,
    portal_link,
    requests_link,
    send,
)

# Defined further down mailer.py (or in a later section); mailer fills these in
# (see _wire there), so they are the same objects mailer itself uses.
LATE = ('c', 'res')

# The names this section defines; mailer re-exports them (mailer.<name> works).
__all__ = (
    'request_received', 'approved', 'revoked', '_days_left', 'package_requested', 'package_alert',
    'package_approved', 'package_revoked', 'declined',
)

# c: defined only in some runs (a command-line flag); there is no stand-in, so it is
#   missing here exactly when it is missing in mailer.
# Also wired when they exist: c, res


def request_received(r):
    """API token request: a receipt to the requester (with a button to follow it) and an alert
    to every admin (with a button to review it) - the same as for the public portal's data requests."""
    ds = r.get("datasetTitle") or r.get("dataset")
    mine = requests_link(r, r["id"])
    where = "the portal" if is_public(r) else "GeoHub"
    text = (f"Hello {r['name']},\n\nWe received your request for API access to \"{ds}\" (reference {r['id']}).\n\n"
            "The Rwanda Space Agency team will review it. You will get an email when it is approved or declined.\n\n"
            f"Follow it here (sign in to {where}):\n{mine}\n")
    res = send(r["email"], f"Rwanda Space Agency: request {r['id']} received", text, _wrap(
        "Your request was received",
        f"<p>Hello {html.escape(r['name'])},</p><p>We received your request for API access to "
        f"<b>{html.escape(ds)}</b> (reference <code>{html.escape(r['id'])}</code>).</p>"
        "<p>The Rwanda Space Agency team will review it. You will get an email when it is approved or declined.</p>"
        + _button(mine, "Follow my request")
        + f'<p style="color:#55636F;font-size:13px">You will be asked to sign in to {where} first.</p>'))
    purposes = ", ".join(r.get("purposes") or []).lower().replace("_", " ") or "-"
    use = "Commercial" if r.get("usageType") == "COMMERCIAL" else "Non-commercial"
    origin = "the public portal" if is_public(r) else "GeoHub (internal)"
    _admin_alert(r, f"New API access request {r['id']} from {r['name']} ({r.get('organisation') or '-'})",
                 f"{r['name']} <{r['email']}>, {r.get('organisation') or '-'} - from {origin}\n"
                 f"Dataset: {ds}\nUse: {use}; purposes: {purposes}\nNote: {r.get('note') or '-'}\n",
                 f"<p><b>{html.escape(r['name'])}</b> &lt;{html.escape(r['email'])}&gt;, "
                 f"{html.escape(r.get('organisation') or '-')} <span style=\"color:#55636F\">· from {origin}</span></p>"
                 f"<p><b>Dataset:</b> {html.escape(ds)}"
                 + (' <span style="color:#F57F29;font-weight:700">(restricted)</span>' if r.get("restricted") else "")
                 + f"<br><b>Use:</b> {use} · {html.escape(purposes)}</p>"
                 + (f"<p><b>Note:</b> {html.escape(r['note'])}</p>" if r.get("note") else ""))
    return res


def approved(r, days, automatic=False):
    c = _cfg()
    ds = r.get("datasetTitle") or r.get("dataset")
    fqn, tok = r["dataset"], r["token"]
    expires = time.strftime("%d %B %Y", time.localtime(r["expires"])) if r.get("expires") else "never"
    raster = is_raster(r, fqn)
    rows = f"{c['public']}/data/{fqn}?token={tok}&limit=100"
    csv = f"{c['public']}/data/{fqn}/download.csv?token={tok}"
    tif = f"{c['public']}/data/{fqn}/download/geotiff?token={tok}"
    py = _code_example(c, fqn, tok, raster)
    # Public portal: the button opens the dataset's Download tab. GeoHub (internal): the same email,
    # its button opens My data access in GeoHub (token, "Use in code" / Jupyter, Python, curl, R, JavaScript).
    portal = is_public(r)
    links = dataset_links(r, fqn) if portal else {"download": requests_link(r, r["id"])}
    how = "approved automatically" if automatic else "approved"
    direct = (f"Image as GeoTIFF (zip):  {tif}\n" if raster
              else f"Rows as JSON:  {rows}\nWhole table as CSV:  {csv}\n")
    on_portal = (f"Access data (sign in with your {'portal' if portal else 'GeoHub'} account):\n{links['download']}\n\n")
    text = (f"Hello {r['name']},\n\nYour request for \"{ds}\" was {how}.\n\n"
            f"Access token: {tok}\nValid until: {expires}\n\n"
            + on_portal +
            "Keep the token private: anyone holding it can read this dataset, and every "
            "download is logged against it.\n")
    subject = (f"RSA Geospatial Data Portal: access granted for {ds}" if automatic
               else f"Rwanda Space Agency: access approved for {ds}")
    note = (" automatically. RSA reviews access regularly and may revoke a token that is misused"
            if automatic else "")
    return send(r["email"], subject, text, _wrap(
        "Your access is ready" if automatic else "Your access was approved",
        f"<p>Hello {html.escape(r['name'])},</p><p>Your request for <b>{html.escape(ds)}</b> "
        f"was approved{note}.</p><p style=\"background:#EAF6FB;border-left:3px solid #009DD7;"
        f"padding:10px 12px\">Access token<br><code style=\"font-size:14px\">{tok}</code><br>"
        f"<span style=\"color:#55636F\">Valid until {expires}</span></p>"
        # Public portal: like the data request email - the token and one "Access data" button
        # (sign in first; the dataset opens on its Download tab, which has the code and Jupyter too).
        + (_dataset_buttons(r, fqn)
           + '<p style="color:#55636F;font-size:13px">Sign in to the portal; the dataset opens on its '
             "<b>Download</b> tab.</p>" if portal else
           f'<p style="margin:14px 0 6px">' + _solid_button(links["download"], "Access data") + "</p>"
           + '<p style="color:#55636F;font-size:13px;margin:0 0 6px">'
           + ("The image as GeoTIFF with its metadata (JSON) and a README, " if raster else
              "Rows, CSV and downloads with the metadata (JSON) and a README, ")
           + "plus Jupyter (<b>Use in code</b>) and ready-to-run code in Python, curl, R and JavaScript.</p>"
           + '<p style="color:#55636F;font-size:13px">Sign in to GeoHub; your request opens in '
             "<b>My data access</b>.</p>")
        + f"<p style=\"color:#55636F\">Keep the token private: every download is logged against it.</p>"))


def revoked(r):
    """API token revoked: the same email as for a data request (reason, button to my requests)."""
    ds = r.get("datasetTitle") or r.get("dataset")
    why = r.get("revokeReason")
    link = requests_link(r)
    text = (f"Hello {r['name']},\n\nYour API access to \"{ds}\" has been revoked by the Rwanda Space Agency. "
            "The token no longer works.\n" + (f"\nReason: {why}\n" if why else "")
            + f"\nYour requests: {link}\nReply to this email if you think this is a mistake.\n")
    return send(r["email"], f"Rwanda Space Agency: access revoked - {ds}", text,
                _wrap("Your access was revoked",
                      f"<p>Hello {html.escape(r['name'])},</p><p>Your API access to <b>{html.escape(ds)}</b> "
                      "has been revoked by the Rwanda Space Agency. The token no longer works.</p>"
                      + (f"<p><b>Reason:</b> {html.escape(why)}</p>" if why else "")
                      + _button(link, "See my requests")
                      + "<p>Reply to this email if you think this is a mistake.</p>"))


# ------------------------------------------------------------------ data requests (public portal)
def _days_left(r):
    return time.strftime("%d %B %Y", time.localtime(r["expires"])) if r.get("expires") else "further notice"


def package_requested(entries):
    """A receipt to the requester, and an alert to every admin with a link that opens the
    request in GeoHub > Data access (GeoHub asks the admin to sign in first)."""
    r = entries[0]
    ref = r.get("group") or r["id"]
    titles = [e.get("dataRequested") or e.get("datasetTitle") or e["dataset"] for e in entries]
    listing = "\n".join(f"  - {t}" for t in titles)
    mine = portal_link(r, f"/profile?tab=access&request={r['id']}")
    text = (f"Hello {r['name']},\n\nWe received your data request (reference {ref}) for:\n"
            f"{listing}\n\nThe Rwanda Space Agency team will review it. You will get an email when it is "
            f"approved or declined.\n\nFollow it here (sign in with your portal account):\n{mine}\n")
    items = "".join(f"<li>{html.escape(t)}</li>" for t in titles)
    res = send(r["email"], f"Rwanda Space Agency: data request {ref} received", text, _wrap(
        "Your data request was received",
        f"<p>Hello {html.escape(r['name'])},</p><p>We received your data request "
        f"(reference <code>{html.escape(ref)}</code>) for:</p><ul>{items}</ul>"
        "<p>The Rwanda Space Agency team will review it. You will get an email when it is approved or declined.</p>"
        + _button(mine, "Follow my request")
        + '<p style="color:#55636F;font-size:13px">You will be asked to sign in to the portal first.</p>'))

    package_alert(entries)
    return res


def package_alert(entries, only=None):
    """The new-request alert to the RSA team (every address from admin_emails()), or to `only`.
    Returns {address: sent?}."""
    r = entries[0]
    ref = r.get("group") or r["id"]
    titles = [e.get("dataRequested") or e.get("datasetTitle") or e["dataset"] for e in entries]
    listing = "\n".join(f"  - {t}" for t in titles)
    portal = os.environ.get("PORTAL_PUBLIC_URL", "http://localhost:5173/geohub").rstrip("/")
    review = f"{portal}/access?request={r['id']}"
    why = r.get("reason") or r.get("note") or "-"
    subject = f"New data request {ref} from {r['name']} ({r.get('organisation')})"
    body_text = (f"{r['name']} <{r['email']}>, phone {r.get('phone') or '-'}\n"
                 f"Institution: {r.get('organisation')} <{r.get('institutionEmail') or '-'}>\n"
                 f"What data:\n{listing}\n\nReason:\n{why}\n\n"
                 f"Review and approve or decline it in GeoHub (sign in with your admin account):\n{review}\n")
    body_html = _wrap("New data request",
                      f"<p><b>{html.escape(r['name'])}</b> &lt;{html.escape(r['email'])}&gt;, "
                      f"{html.escape(r.get('phone') or '-')}<br>{html.escape(r.get('organisation') or '-')} "
                      f"&lt;{html.escape(r.get('institutionEmail') or '-')}&gt;</p>"
                      f"<p><b>What data:</b> {html.escape(', '.join(titles))}</p>"
                      f"<p><b>Reason:</b> {html.escape(why)}</p>"
                      + _button(review, "Review the request")
                      + f"<p style=\"color:#55636F;font-size:13px\">Reference {html.escape(ref)}. "
                      "You will be asked to sign in to GeoHub with your admin account first.</p>")
    admins = only or admin_emails()
    if not admins:
        print("[email] no admin to alert: set GEOHUB_TEAM or create an admin account")
    out = {}
    for a in admins:                                    # one email each: a bad address can't block the others
        try:
            out[a] = send(a, subject, body_text, body_html)
        except Exception as e:                          # noqa: BLE001
            print(f"[email] alert to {a} failed: {e}")
            out[a] = False
    return out


def package_approved(r, days):
    """Approved: one "Access data" button to My data access (sign in first if needed), where the
    request has a "Get data" window per dataset: download, metadata, README, Jupyter, code. It also
    works for datasets that are not published on the portal (e.g. from GeoHub Enterprise)."""
    fqns = r.get("datasets") or ([r["dataset"]] if r.get("dataset") else [])
    titles = r.get("datasetTitles") or [f.split(".")[-1] for f in fqns]
    until = _days_left(r)
    asked = r.get("dataRequested")
    link = portal_link(r, f"/profile?tab=access&request={r['id']}")
    pairs = list(zip(fqns, titles))
    text = (f"Hello {r['name']},\n\nYour data request{f' ({asked})' if asked else ''} was approved.\n\n"
            "Datasets:\n" + "".join(f"  - {t}\n" for t in titles) + "\n"
            + (f"Access token: {r['token']}\n\n" if r.get("token") else "")
            + (f"Note from the RSA team: {r['decisionReason']}\n\n" if r.get("decisionReason") else "")
            + f"Access data (sign in with your portal account):\n{link}\n\n"
            f"Access lasts until {until} (30 days). Cite the Rwanda Space Agency when you use the data.\n")
    items = "".join(
        f"<li>{html.escape(t)}"
        + (' <span style="background:#F57F29;color:#fff;border-radius:999px;padding:1px 8px;font-size:11px">Image</span>'
           if is_raster(r, f) else "") + "</li>" for f, t in pairs)
    token_box = (f"<p style=\"background:#EAF6FB;border-left:3px solid #009DD7;padding:10px 12px\">Access token "
                 f"(for all these datasets)<br><code style=\"font-size:14px\">{html.escape(r['token'])}</code><br>"
                 f"<span style=\"color:#55636F\">Valid until {until}</span></p>") if r.get("token") else ""
    return send(r["email"], "Rwanda Space Agency: your data request was approved", text, _wrap(
        "Your data request was approved",
        f"<p>Hello {html.escape(r['name'])},</p><p>Your data request"
        f"{(' (<i>' + html.escape(asked) + '</i>)') if asked else ''} was approved.</p>"
        + token_box
        + f"<p style=\"margin-bottom:4px\"><b>Your datasets</b></p><ul style=\"margin-top:4px\">{items}</ul>"
        + (f"<p style=\"background:#F4F6F8;border-left:3px solid #009DD7;padding:10px 12px\"><b>Note from the "
           f"RSA team:</b> {html.escape(r['decisionReason'])}</p>" if r.get("decisionReason") else "")
        + f'<p style="margin:14px 0 6px">' + _solid_button(link, "Access data") + "</p>"
        + '<p style="color:#55636F;font-size:13px;margin:0 0 6px">Sign in to the portal; your request opens in '
          "<b>My data access</b>. Use <b>Get data</b> for each dataset: download (with its metadata and README), "
          "Jupyter, and code in Python, curl, R and JavaScript.</p>"
        + f"<p style=\"color:#55636F\">Access lasts until <b>{until}</b> (30 days). "
        "Cite the Rwanda Space Agency when you use the data.</p>"))


def package_revoked(r):
    ds = r.get("datasetTitle") or r.get("dataset")
    why = r.get("revokeReason")
    text = (f"Hello {r['name']},\n\nYour access to \"{ds}\" has been revoked by the Rwanda Space Agency. "
            "The download link no longer works.\n" + (f"\nReason: {why}\n" if why else "")
            + f"\nYour requests: {portal_link(r)}\nReply to this email if you think this is a mistake.\n")
    return send(r["email"], f"Rwanda Space Agency: data access revoked - {ds}", text,
                _wrap("Your data access was revoked",
                      f"<p>Hello {html.escape(r['name'])},</p><p>Your access to <b>{html.escape(ds)}</b> "
                      "has been revoked by the Rwanda Space Agency. The download link no longer works.</p>"
                      + (f"<p><b>Reason:</b> {html.escape(why)}</p>" if why else "")
                      + _button(portal_link(r), "See my requests")
                      + "<p>Reply to this email if you think this is a mistake.</p>"))


def declined(r):
    asked = r.get("dataRequested") or r.get("datasetTitle") or r.get("dataset")
    why = r.get("declineReason")
    link = requests_link(r)
    what = "data request" if r.get("kind") == "package" else "API access request"
    text = (f"Hello {r['name']},\n\nThe Rwanda Space Agency could not approve your {what} "
            f"({asked}).\n" + (f"\nReason: {why}\n" if why else "")
            + f"\nYour requests: {link}\nReply to this email if you have questions or want to send more information.\n")
    return send(r["email"], f"Rwanda Space Agency: {what} not approved", text, _wrap(
        f"Your {what} was not approved",
        f"<p>Hello {html.escape(r['name'])},</p><p>The Rwanda Space Agency could not approve your {what} "
        f"(<i>{html.escape(asked or '')}</i>).</p>" + (f"<p><b>Reason:</b> {html.escape(why)}</p>" if why else "")
        + _button(link, "See my requests")
        + "<p>Reply to this email if you have questions or want to send more information.</p>"))
