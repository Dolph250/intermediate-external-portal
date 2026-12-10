"""
mailer.py - the emails access_api.py sends.

    request received  ->  to the requester (and a copy to the GeoHub team)
    approved          ->  to the requester, with the token and how to use it
    revoked           ->  to the requester

    data request (public portal, kind "package"):
    package_requested ->  to the requester (one email for all datasets) + team alert
    package_approved  ->  to the requester: private download link, valid 30 days
    package_revoked   ->  to the requester: the link no longer works
    declined          ->  to the requester: the request was refused (with the reason)

Configure once, in the window that starts access_api.py:

    set SMTP_HOST=smtp.gmail.com          (Outlook/Office 365: smtp.office365.com)
    set SMTP_PORT=587
    set SMTP_USER=geohub.rsa@gmail.com
    set SMTP_PASSWORD=<app password>      Gmail: Google account > Security > App passwords
    set SMTP_FROM=GeoHub Catalogue <geohub.rsa@gmail.com>
    set GEOHUB_TEAM=you@example.com,colleague@example.com   (new-request alerts)
    set ACCESS_PUBLIC_URL=http://<this-pc-ip>:8081/geohub-access   (what requesters call)

Without SMTP_HOST nothing is sent: each message is printed in the console
instead, so the flow still works while you set mail up.
"""
import rwanda_time  # noqa: F401  (first: every time below is Rwanda time)
import html
import os
import smtplib
import ssl
import sys
import time

for _stream in (sys.stdout, sys.stderr):       # never fail on "—" or "é" in a log line
    try:
        _stream.reconfigure(encoding="utf-8", errors="backslashreplace")
    except Exception:                          # noqa: BLE001
        pass
from email.message import EmailMessage


def _tls():
    """TLS for the mail server. SMTP_TLS_VERIFY=0 accepts a certificate that does not match (a mail
    server reached by its IP address, e.g. RSA's 197.243.27.181): the connection is still encrypted."""
    ctx = ssl.create_default_context()
    if os.environ.get("SMTP_TLS_VERIFY", "1").strip().lower() in ("0", "false", "no", "off"):
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _tls_name(c):
    """The name on the mail server's certificate (SMTP_TLS_NAME) when SMTP_HOST is an IP address."""
    return (os.environ.get("SMTP_TLS_NAME") or "").strip() or c["host"]


def _cfg():
    return {
        "host": os.environ.get("SMTP_HOST", ""),
        "port": int((os.environ.get("SMTP_PORT") or "587").strip()),
        "user": os.environ.get("SMTP_USER", ""),
        "password": os.environ.get("SMTP_PASSWORD", ""),
        "sender": os.environ.get("SMTP_FROM") or os.environ.get("SMTP_USER", ""),
        "team": [x.strip() for x in os.environ.get("GEOHUB_TEAM", "").split(",") if x.strip()],
        "public": os.environ.get("ACCESS_PUBLIC_URL", "http://localhost:8030").rstrip("/"),
        # Sending over HTTPS (port 443) for networks that block SMTP ports 25/465/587/2525:
        # MAIL_API=brevo|sendgrid|resend and MAIL_API_KEY=<key>. SMTP_FROM is the sender.
        "api": (os.environ.get("MAIL_API") or "").strip().lower(),
        "api_key": (os.environ.get("MAIL_API_KEY") or "").strip(),
    }


_API_URLS = {"brevo": "https://api.brevo.com/v3/smtp/email",
             "sendgrid": "https://api.sendgrid.com/v3/mail/send",
             "resend": "https://api.resend.com/emails"}


def _send_api(c, to, cc, subject, text, html_body):
    """Send through an e-mail service's HTTPS API. Raises on failure."""
    import requests
    from email.utils import parseaddr
    name, addr = parseaddr(c["sender"])
    kind, key = c["api"], c["api_key"]
    if kind not in _API_URLS:
        raise ValueError(f"MAIL_API must be one of {', '.join(_API_URLS)} (got {kind!r})")
    if not key or not addr:
        raise ValueError("MAIL_API_KEY and SMTP_FROM (the sender address) must be set")
    if kind == "brevo":
        body = {"sender": {"email": addr, **({"name": name} if name else {})}, "subject": subject,
                "to": [{"email": t} for t in to], "textContent": text}
        if cc:
            body["cc"] = [{"email": t} for t in cc]
        if html_body:
            body["htmlContent"] = html_body
        headers = {"api-key": key}
    elif kind == "sendgrid":
        pers = {"to": [{"email": t} for t in to]}
        if cc:
            pers["cc"] = [{"email": t} for t in cc]
        content = [{"type": "text/plain", "value": text}]
        if html_body:
            content.append({"type": "text/html", "value": html_body})
        body = {"personalizations": [pers], "from": {"email": addr, **({"name": name} if name else {})},
                "subject": subject, "content": content}
        headers = {"Authorization": f"Bearer {key}"}
    else:  # resend
        body = {"from": c["sender"], "to": to, "subject": subject, "text": text}
        if cc:
            body["cc"] = cc
        if html_body:
            body["html"] = html_body
        headers = {"Authorization": f"Bearer {key}"}
    r = requests.post(_API_URLS[kind], json=body, headers=headers, timeout=30)
    if r.status_code >= 300:
        raise RuntimeError(f"{kind} answered {r.status_code}: {r.text[:300]}")


def admin_emails():
    """Everyone who should hear about a new data request: GEOHUB_TEAM, PORTAL_ADMIN_EMAILS
    and every GeoHub account marked admin (GEOHUB_DATA/portal_users.json)."""
    out = []
    for var in ("GEOHUB_TEAM", "PORTAL_ADMIN_EMAILS"):
        out += [x.strip().lower() for x in os.environ.get(var, "").split(",") if x.strip()]
    try:
        import json
        from pathlib import Path
        f = Path(os.path.expanduser(os.environ.get("GEOHUB_DATA", "~/geohub_data"))) / "portal_users.json"
        if f.exists():
            out += [e.lower() for e, u in json.loads(f.read_text(encoding="utf-8")).items()
                    if isinstance(u, dict) and u.get("isAdmin") and u.get("status", "active") != "disabled"]
    except Exception as e:
        print("[email] could not read the GeoHub admin list:", e)
    return list(dict.fromkeys(out))                      # no duplicates, keep order


def portal_link(r, path="/profile?tab=access"):
    """Link to the public portal page (sign-in first if needed, then straight back here)."""
    base = (r.get("portalUrl") or os.environ.get("PUBLIC_PORTAL_URL")
            or "http://localhost:5180/rsa-data-portal").rstrip("/")
    return f"{base}{path}"


def is_public(r):
    """Asked on the public data portal (its accounts), or inside GeoHub (staff)."""
    return r.get("source") == "public" or bool(r.get("portalUrl")) or r.get("kind") == "package"


def internal_link(path="/profile?tab=access"):
    """A page of the internal GeoHub portal (sign-in first if needed, then straight back here)."""
    return os.environ.get("PORTAL_PUBLIC_URL", "http://localhost:5173/geohub").rstrip("/") + path


def requests_link(r, request_id=None):
    """The requester's own "My data access" page, on the portal they asked from."""
    path = f"/profile?tab=access{f'&request={request_id}' if request_id else ''}"
    return portal_link(r, path) if is_public(r) else internal_link(path)


def _token_box(tok, until):
    return (f"<p style=\"background:#EAF6FB;border-left:3px solid #009DD7;padding:10px 12px\">Access token<br>"
            f"<code style=\"font-size:14px\">{html.escape(tok)}</code><br>"
            f"<span style=\"color:#55636F\">Valid until {until}</span></p>")


def _admin_alert(r, subject, text_lines, html_lines):
    """One email to each admin, with a button that opens the request in GeoHub > Data access."""
    review = internal_link(f"/access?request={r['id']}")
    body_text = text_lines + f"\nReview and approve or decline it in GeoHub (sign in with your admin account):\n{review}\n"
    body_html = _wrap(subject.split(" from ")[0], html_lines + _button(review, "Review the request")
                      + f"<p style=\"color:#55636F;font-size:13px\">Reference {html.escape(r.get('group') or r['id'])}. "
                      "You will be asked to sign in to GeoHub with your admin account first.</p>")
    admins = admin_emails()
    if not admins:
        print("[email] no admin to alert: set GEOHUB_TEAM or create an admin account")
    for a in admins:                                    # one email each: a bad address can't block the others
        send(a, subject, body_text, body_html)


def _button(url, label):
    return (f'<p style="margin:22px 0"><a href="{html.escape(url)}" style="display:inline-block;background:#009DD7;'
            f'color:#fff;padding:12px 24px;border-radius:999px;text-decoration:none;font-weight:600">{label}</a></p>')


def _outline_button(url, label):
    return (f'<a href="{html.escape(url)}" style="display:inline-block;margin:0 6px 8px 0;border:1.5px solid #009DD7;'
            f'color:#0079A8;padding:9px 18px;border-radius:999px;text-decoration:none;font-weight:600;font-size:14px">{label}</a>')


def _solid_button(url, label):
    return (f'<a href="{html.escape(url)}" style="display:inline-block;margin:0 6px 8px 0;background:#009DD7;'
            f'border:1.5px solid #009DD7;color:#fff;padding:9px 18px;border-radius:999px;text-decoration:none;'
            f'font-weight:600;font-size:14px">{label}</a>')


def is_raster(r, fqn=None):
    """Is this dataset an image? access_api / public_api note it on the request ("dataKinds")."""
    kinds = r.get("dataKinds") or {}
    return kinds.get(fqn or r.get("dataset")) == "raster"


def dataset_links(r, fqn):
    """The dataset's page on the public portal, one link per action. ?signin=1: the portal asks
    the person to sign in first (if needed), then opens that exact place."""
    from urllib.parse import quote
    page = f"/datasets/{quote(fqn, safe='')}?tab=data&view="
    return {
        "preview": portal_link(r, f"{page}preview&signin=1"),
        "visualize": portal_link(r, f"{page}visualize&signin=1"),
        "api": portal_link(r, f"{page}download&focus=code&signin=1"),
        "download": portal_link(r, f"{page}download&signin=1"),
    }


def _dataset_buttons(r, fqn):
    """One button, "Access data": it opens the dataset's Download tab, which has everything
    (format choice, metadata, README, Jupyter, and code in Python, curl, R and JavaScript)."""
    L = dataset_links(r, fqn)
    return (f'<p style="margin:14px 0 6px">' + _solid_button(L["download"], "Access data") + "</p>"
            + '<p style="color:#55636F;font-size:13px;margin:0 0 6px">'
            + ("The image as GeoTIFF with its metadata (JSON) and a README, "
               if is_raster(r, fqn) else
               "Choose the format (GeoJSON, Shapefile, CSV, KML, GeoPackage, Excel…), with the metadata (JSON) and a README, ")
            + "plus Jupyter and ready-to-run code in Python, curl, R and JavaScript.</p>")


def _code_example(c, fqn, tok, raster):
    """The short Python example in the email: rows for a table/layer, the GeoTIFF zip for an image."""
    if raster:
        return (f"import io, zipfile, requests, rasterio\n"
                f"r = requests.get(\"{c['public']}/data/{fqn}/download/geotiff\",\n"
                f"    params={{\"token\": \"{tok}\"}}, timeout=600)\n"
                f"zipfile.ZipFile(io.BytesIO(r.content)).extractall(\"image\")\n"
                f"# then: rasterio.open(\"image/<name>.tif\")")
    return (f"import requests\nrows = requests.get(\"{c['public']}/data/{fqn}\",\n"
            f"    params={{\"token\": \"{tok}\", \"limit\": 1000}}).json()")


LAYOUT = "2026-10-28: internal = public, one Access data button"     # printed at start-up: shows which mailer.py is running


def check():
    return f"{_check_smtp()}  [email layout {LAYOUT}]"


def _check_smtp():
    """Start-up check: can we log in to the mail server? Returns a one-line status."""
    c = _cfg()
    if c["api"]:
        if not c["api_key"]:
            return f"email: NOT WORKING - MAIL_API={c['api']} but MAIL_API_KEY is empty"
        return f"email: ON - sending over HTTPS with {c['api']} as {c['sender']}"
    if not c["host"]:
        return "email: OFF (SMTP_HOST not set) - emails are only printed in this window, nobody receives them"
    try:
        if c["port"] == 465:
            server = smtplib.SMTP_SSL(c["host"], 465, timeout=15, context=_tls())
        else:
            server = smtplib.SMTP(c["host"], c["port"], timeout=15)
            server._host = _tls_name(c)
            server.starttls(context=_tls())
        with server:
            if c["user"]:
                server.login(c["user"], c["password"])
        return f"email: ON - {c['host']} accepted the login for {c['user']}"
    except Exception as e:
        t = str(e)
        if "Application-specific password" in t or "BadCredentials" in t or "535" in t:
            why = ("Gmail refused the password. SMTP_PASSWORD must be a 16-letter App Password "
                   "(https://myaccount.google.com/apppasswords), typed without spaces")
        else:
            why = f"{type(e).__name__}: {e}"
        return f"email: NOT WORKING - {why}"


def send(to, subject, text, html_body=None, cc=None):
    """Send one message. Returns {"sent": bool, "to": ..., "error": ...}; never raises,
    so a mail problem cannot break a request or an approval."""
    c = _cfg()
    to = [to] if isinstance(to, str) else list(to)
    if c["api"]:
        try:
            _send_api(c, to, list(cc or []), subject, text, html_body)
            print(f"[email] sent to {', '.join(to)} via {c['api']}: {subject}")
            return {"sent": True, "to": to}
        except Exception as e:
            print(f"[email] FAILED to {', '.join(to)} via {c['api']} ({subject}): {type(e).__name__}: {e}")
            return {"sent": False, "to": to, "error": f"{c['api']}: {e}"}
    if not c["host"]:
        print(f"\n--- email not sent (SMTP_HOST unset) ---\nTo: {', '.join(to)}\n"
              f"Subject: {subject}\n\n{text}\n---------------------------------------\n")
        return {"sent": False, "to": to, "error": "SMTP_HOST is not set; printed in the console."}
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = c["sender"], ", ".join(to), subject
    if cc:
        msg["Cc"] = ", ".join(cc)
    msg.set_content(text)
    if html_body:
        msg.add_alternative(html_body, subtype="html")
    try:
        if c["port"] == 465:
            server = smtplib.SMTP_SSL(c["host"], 465, timeout=20,
                                      context=_tls())
        else:
            server = smtplib.SMTP(c["host"], c["port"], timeout=20)
            server._host = _tls_name(c)
            server.starttls(context=_tls())
        with server:
            if c["user"]:
                server.login(c["user"], c["password"])
            server.send_message(msg)
        print(f"[email] sent to {', '.join(to)}: {subject}")
        return {"sent": True, "to": to}
    except Exception as e:
        print(f"[email] FAILED to {', '.join(to)} ({subject}): {type(e).__name__}: {e}")
        text = str(e)
        if "Application-specific password" in text or "InvalidSecondFactor" in text:
            hint = ("Gmail wants an App Password, not your normal password. Create one at "
                    "https://myaccount.google.com/apppasswords (2-Step Verification must be on) "
                    "and put its 16 letters, without spaces, in SMTP_PASSWORD.")
        elif "535" in text or "BadCredentials" in text:
            hint = "The mail server refused SMTP_USER / SMTP_PASSWORD. Check both."
        elif isinstance(e, (smtplib.SMTPServerDisconnected, TimeoutError, OSError)):
            hint = (f"Could not talk to {c['host']}:{c['port']}. Use port 587 (or 465), and "
                    "check that this network (or VPN) lets the PC reach the mail server. If every mail "
                    "port is blocked, send over HTTPS instead: set MAIL_API (brevo, sendgrid or resend) "
                    "and MAIL_API_KEY.")
        else:
            hint = f"{type(e).__name__}: {e}"
        return {"sent": False, "to": to, "error": hint}


def _wrap(title, body_html):
    return f"""<div style="font-family:Segoe UI,Arial,sans-serif;max-width:600px;color:#1D2A35">
<div style="border-top:4px solid #009DD7;padding:18px 0 4px"><b style="font-size:17px">{title}</b></div>
{body_html}
<p style="color:#8A949E;font-size:12px;margin-top:28px">GeoHub Catalogue, Rwanda Space Agency.
This is an automatic message.</p></div>"""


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


if __name__ == "__main__":
    # Check the email settings:  python mailer.py test you@example.com
    import sys
    if len(sys.argv) == 3 and sys.argv[1] == "test":
        c = _cfg()
        print(f"SMTP_HOST={c['host'] or '(not set)'}  SMTP_PORT={c['port']}  SMTP_USER={c['user'] or '(not set)'}  "
              f"SMTP_PASSWORD={'set' if c['password'] else '(not set)'}  GEOHUB_TEAM={','.join(c['team']) or '(not set)'}")
        print(check()); print("admins alerted on new requests:", ", ".join(admin_emails()) or "(none)")
        res = send(sys.argv[2], "GeoHub email test", "If you can read this, GeoHub email works.")
        print("SENT - check the inbox (and Spam)." if res["sent"] else f"NOT SENT: {res['error']}")
    else:
        print("usage: python mailer.py test you@example.com")
