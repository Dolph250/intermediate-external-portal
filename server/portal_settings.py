"""Settings shared by public_api.py, portal_db.py and portal_auth.py. Read once, after
public_api.py has loaded ~/.geohub.env, so the values match what public_api.py used before."""
import os
from pathlib import Path

DB_URL = os.environ.get("PUBLIC_DB_URL", "dbname=rsa_public_portal user=postgres host=localhost")
DATA = Path(os.path.expanduser(os.environ.get("GEOHUB_DATA", "~/geohub_data")))
DATA.mkdir(parents=True, exist_ok=True)
TOKEN_DAYS = 7                                   # sign-in session length
