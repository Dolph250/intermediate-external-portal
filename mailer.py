"""
mailer.py - the emails access_api.py sends.

    request received  ->  to the requester (and a copy to the GeoHub team)
    approved          ->  to the requester, with the token and how to use it
    revoked           ->  to the requester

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
import html
import os
import smtplib
import ssl
import time
from email.message import EmailMessage


def _cfg():
    return {
        "host": os.environ.get("SMTP_HOST", ""),
        "port": int(os.environ.get("SMTP_PORT", "587")),
        "user": os.environ.get("SMTP_USER", ""),
        "password": os.environ.get("SMTP_PASSWORD", ""),
        "sender": os.environ.get("SMTP_FROM") or os.environ.get("SMTP_USER", ""),
        "team": [x.strip() for x in os.environ.get("GEOHUB_TEAM", "").split(",") if x.strip()],
        "public": os.environ.get("ACCESS_PUBLIC_URL", "http://localhost:8030").rstrip("/"),
    }


def send(to, subject, text, html_body=None, cc=None):
    """Send one message. Returns {"sent": bool, "to": ..., "error": ...}; never raises,
    so a mail problem cannot break a request or an approval."""
    c = _cfg()
    to = [to] if isinstance(to, str) else list(to)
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
                                      context=ssl.create_default_context())
        else:
            server = smtplib.SMTP(c["host"], c["port"], timeout=20)
            server.starttls(context=ssl.create_default_context())
        with server:
            if c["user"]:
                server.login(c["user"], c["password"])
            server.send_message(msg)
        return {"sent": True, "to": to}
    except Exception as e:
        print("email failed:", type(e).__name__, e)
        text = str(e)
        if "Application-specific password" in text or "InvalidSecondFactor" in text:
            hint = ("Gmail wants an App Password, not your normal password. Create one at "
                    "https://myaccount.google.com/apppasswords (2-Step Verification must be on) "
                    "and put its 16 letters, without spaces, in SMTP_PASSWORD.")
        elif "535" in text or "BadCredentials" in text:
            hint = "The mail server refused SMTP_USER / SMTP_PASSWORD. Check both."
        elif isinstance(e, (smtplib.SMTPServerDisconnected, TimeoutError, OSError)):
            hint = (f"Could not talk to {c['host']}:{c['port']}. Use port 587 (or 465), and "
                    "check that this network (or VPN) lets the PC reach the mail server.")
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
    """To the requester, and a heads-up to the team."""
    c = _cfg()
    ds = r.get("datasetTitle") or r.get("dataset")
    text = (f"Hello {r['name']},\n\nWe received your request for access to \"{ds}\".\n"
            f"Reference: {r['id']}\nStatus: pending review\n\n"
            "A member of the GeoHub team will review it. When it is approved you will get a "
            "second email with your access token and instructions.\n")
    res = send(r["email"], f"GeoHub: request received for {ds}", text, _wrap(
        "Your request was received",
        f"<p>Hello {html.escape(r['name'])},</p><p>We received your request for access to "
        f"<b>{html.escape(ds)}</b>.</p><p>Reference: <code>{r['id']}</code><br>Status: "
        f"pending review</p><p>When it is approved you will receive a second email with your "
        f"access token.</p>"))
    if c["team"]:
        send(c["team"], f"GeoHub: new access request for {ds}",
             f"{r['name']} ({r['email']}, {r.get('organisation', '')}) asks for {ds}.\n"
             f"Usage: {r.get('usageType')}; purposes: {', '.join(r.get('purposes') or [])}\n"
             f"Note: {r.get('note') or '-'}\n\nReview it on the Data access page of the portal.")
    return res


def approved(r, days):
    c = _cfg()
    ds = r.get("datasetTitle") or r.get("dataset")
    fqn, tok = r["dataset"], r["token"]
    expires = time.strftime("%d %B %Y", time.localtime(r["expires"])) if r.get("expires") else "never"
    rows = f"{c['public']}/data/{fqn}?token={tok}&limit=100"
    csv = f"{c['public']}/data/{fqn}/download.csv?token={tok}"
    py = (f"import requests\nrows = requests.get(\"{c['public']}/data/{fqn}\",\n"
          f"    params={{\"token\": \"{tok}\", \"limit\": 1000}}).json()")
    text = (f"Hello {r['name']},\n\nYour request for \"{ds}\" was approved.\n\n"
            f"Access token: {tok}\nValid until: {expires}\n\n"
            f"Rows as JSON:  {rows}\nWhole table as CSV:  {csv}\n\nIn Python:\n{py}\n\n"
            "Keep the token private: anyone holding it can read this dataset, and every "
            "download is logged against it.\n")
    return send(r["email"], f"GeoHub: access approved for {ds}", text, _wrap(
        "Your access was approved",
        f"<p>Hello {html.escape(r['name'])},</p><p>Your request for <b>{html.escape(ds)}</b> "
        f"was approved.</p><p style=\"background:#EAF6FB;border-left:3px solid #009DD7;"
        f"padding:10px 12px\">Access token<br><code style=\"font-size:14px\">{tok}</code><br>"
        f"<span style=\"color:#55636F\">Valid until {expires}</span></p>"
        f"<p><a href=\"{html.escape(rows)}\">Rows as JSON</a> &nbsp;·&nbsp; "
        f"<a href=\"{html.escape(csv)}\">Download CSV</a></p>"
        f"<pre style=\"background:#F4F6F8;padding:10px;font-size:12px\">{html.escape(py)}</pre>"
        f"<p>Keep the token private: every download is logged against it.</p>"))


def revoked(r):
    ds = r.get("datasetTitle") or r.get("dataset")
    text = (f"Hello {r['name']},\n\nYour access token for \"{ds}\" has been revoked and no "
            "longer works. Reply to this email if you think this is a mistake.\n")
    return send(r["email"], f"GeoHub: access revoked for {ds}", text,
                _wrap("Your access was revoked", f"<p>{html.escape(text)}</p>"))
