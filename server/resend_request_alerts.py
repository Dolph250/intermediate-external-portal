"""Send the "New data request" alert again to the RSA team, for requests already made.

Who gets it: the same list as a new request (mailer.admin_emails(): GEOHUB_TEAM, PORTAL_ADMIN_EMAILS
and every GeoHub account marked admin), or only the addresses given with --to.

  python resend_request_alerts.py --dry                 list the pending requests and the recipients
  python resend_request_alerts.py                       alert for every pending request
  python resend_request_alerts.py --ref 9FF878DF        only these references (several allowed)
  python resend_request_alerts.py --to a@x.org,b@y.org  only these addresses (e.g. a test to yourself)
  python resend_request_alerts.py --status all          also approved / declined ones (default: pending)

In the Docker stack: docker compose exec geohub-public-api python resend_request_alerts.py --dry
"""
import rwanda_time  # noqa: F401  (first: every time below is Rwanda time)
import argparse

import access_api as access
import mailer


def groups(status):
    """{reference: [entries]} of the requests asked on the public portal, newest first."""
    out = {}
    for r in access.load()["requests"]:
        if status != "all" and r.get("status") != status:
            continue
        if not mailer.is_public(r):
            continue
        out.setdefault(str(r.get("group") or r["id"]), []).append(r)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ref", nargs="*", default=[], help="references (e.g. 9FF878DF) or request ids")
    ap.add_argument("--to", default="", help="comma-separated addresses instead of the whole team")
    ap.add_argument("--status", default="pending", help="pending (default), approved, declined or all")
    ap.add_argument("--dry", action="store_true", help="only list what would be sent")
    a = ap.parse_args()

    only = [x.strip().lower() for x in a.to.split(",") if x.strip()] or None
    who = only or mailer.admin_emails()
    want = {x.strip().lower() for x in a.ref}
    todo = {k: v for k, v in groups(a.status).items()
            if not want or k.lower() in want or any(e["id"].lower() in want for e in v)}

    print(f"Recipients ({len(who)}): {', '.join(who) or 'NOBODY - set GEOHUB_TEAM in the server .env'}")
    print(f"Requests ({len(todo)}):")
    for ref, entries in todo.items():
        r = entries[0]
        print(f"  {ref}  {r.get('requested', '')}  {r.get('status')}  {r.get('name')} ({r.get('organisation')})"
              f"  - {r.get('dataRequested') or r.get('datasetTitle') or r.get('dataset')}")
    if a.dry or not todo or not who:
        return
    for ref, entries in todo.items():
        res = mailer.package_alert(entries, only)
        ok = [k for k, v in res.items() if isinstance(v, dict) and v.get("sent")]
        bad = [k for k in res if k not in ok]
        print(f"{ref}: sent to {len(ok)}" + (f"; FAILED for {', '.join(bad)}" if bad else ""))


if __name__ == "__main__":
    main()
