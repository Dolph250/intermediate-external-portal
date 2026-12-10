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
import importlib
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


# ---------------------------------------------------------------- sections in their own files
# Most of this service lives in mailer_*.py, one file per section. Each is imported where its code
# used to be (so its routes register in the same order), and every name it defines is re-exported here, so
# mailer.<name> still works for the modules that use it.
# Started directly (python mailer.py) this module is "__main__"; registering it under its own name
# too means the sections, which import from mailer, get this same module, not a copy.
sys.modules.setdefault("mailer", sys.modules[__name__])
_SECTIONS = []      # section modules imported below, in order


def _wire():
    """Give each section the names it lists in LATE: things defined further down this file or in a
    later section. Called after every section import and once at the end, so a section always sees
    what mailer itself would see at that point."""
    g = globals()
    for m in _SECTIONS:
        for n in getattr(m, "LATE", ()):
            if n in g:
                setattr(m, n, g[n])


def _section(name):
    """Import one section here (its routes register now), re-export its names, wire."""
    m = importlib.import_module(name)
    if not hasattr(m, "__all__"):       # the section was imported first and is only half loaded
        raise ImportError(f"import mailer before {name}: mailer loads the sections")
    _SECTIONS.append(m)
    globals().update({n: getattr(m, n) for n in m.__all__ if hasattr(m, n)})   # some exist only with a flag
    _wire()

_section("mailer_send")


_section("mailer_requests")


_wire()   # every section now sees the final names (see _wire)
from mailer_send import _cfg, admin_emails, check, send  # noqa: E402  (used below)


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
