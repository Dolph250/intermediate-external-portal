"""Connecting (TLS) and sending, and the HTML frame of every e-mail.
Moved from mailer.py."""
import html
import os
import smtplib
import ssl
from email.message import EmailMessage

# Defined further down mailer.py (or in a later section); mailer fills these in
# (see _wire there), so they are the same objects mailer itself uses.
LATE = ('c',)

# The names this section defines; mailer re-exports them (mailer.<name> works).
__all__ = (
    '_tls', '_tls_name', '_cfg', '_API_URLS', '_send_api', 'admin_emails', 'portal_link', 'is_public',
    'internal_link', 'requests_link', '_token_box', '_admin_alert', '_button', '_outline_button',
    '_solid_button', 'is_raster', 'dataset_links', '_dataset_buttons', '_code_example', 'LAYOUT',
    'check', '_check_smtp', 'send', '_wrap',
)

# c: defined only in some runs (a command-line flag); there is no stand-in, so it is
#   missing here exactly when it is missing in mailer.
# Also wired when they exist: c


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
