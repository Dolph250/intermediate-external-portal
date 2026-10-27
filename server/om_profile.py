"""Pick which OpenMetadata the portal uses with one setting: OM_PROFILE.

In ~/.geohub.env (server) or your local settings file, keep every server's address and token
under its own name, and choose one:

    OM_PROFILE=collate                       # or: local, public ... (any name below)
    COLLATE_OM_URL=https://wheelsgaming-com.free-1.getcollate.cloud
    COLLATE_OM_TOKEN=...
    LOCAL_OM_URL=http://localhost:8585
    LOCAL_OM_TOKEN=...
    # PUBLIC_OM_URL=https://catalogue.space.gov.rw     later
    # PUBLIC_OM_TOKEN=...

With OM_PROFILE set, OM_URL and OM_TOKEN are taken from <PROFILE>_OM_URL / <PROFILE>_OM_TOKEN
(the address may end with /api/v1 or not). Without OM_PROFILE, OM_URL / OM_TOKEN are used as
before, so nothing changes until you add it. Switching = change OM_PROFILE and restart.

Imported by every module that reads OM_URL, before it reads it; safe to import many times.
"""
import os
import sys


def _api(url):
    url = (url or "").strip().rstrip("/")
    return url if not url or url.endswith("/api/v1") else url + "/api/v1"


def apply():
    name = (os.environ.get("OM_PROFILE") or "").strip()
    if not name:
        return None
    key = name.upper().replace("-", "_")
    url, token = os.environ.get(f"{key}_OM_URL"), os.environ.get(f"{key}_OM_TOKEN")
    if not url or not token:
        print(f"OM_PROFILE={name}: {key}_OM_URL and {key}_OM_TOKEN must both be set; "
              f"using OM_URL / OM_TOKEN instead.", file=sys.stderr)
        return None
    os.environ["OM_URL"] = _api(url)
    os.environ["OM_TOKEN"] = token
    return name


ACTIVE = apply()
