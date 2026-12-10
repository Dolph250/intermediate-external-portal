"""Visitor passwords (scrypt) and sign-in tokens (signed with PUBLIC_AUTH_SECRET) for the public
portal. Used by public_api.py and public_accounts.py."""
import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import time

from fastapi import HTTPException

from portal_db import query
from portal_settings import DATA, TOKEN_DAYS


def hash_password(pw):
    """scrypt (memory-hard) with a random salt; the password itself is never stored."""
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(pw.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=64)
    return "scrypt$16384$8$1$" + base64.b64encode(salt).decode() + "$" + base64.b64encode(dk).decode()


def check_password(pw, stored):
    try:
        algo, n, r, p, salt, dk = stored.split("$")
        got = hashlib.scrypt(pw.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p),
                             dklen=len(base64.b64decode(dk)))
        return hmac.compare_digest(got, base64.b64decode(dk))
    except Exception:
        return False


def password_ok(pw):
    return 8 <= len(pw) <= 64 and all(re.search(x, pw) for x in (r"[A-Z]", r"[a-z]", r"\d", r"[^A-Za-z0-9]"))


def _secret():
    s = os.environ.get("PUBLIC_AUTH_SECRET")
    if s:
        return s.encode()
    f = DATA / ".public_auth_secret"
    if not f.exists():
        f.write_text(secrets.token_urlsafe(48))
        try:
            os.chmod(f, 0o600)
        except OSError:
            pass
    return f.read_text().strip().encode()


SECRET = _secret()
_b64 = lambda b: base64.urlsafe_b64encode(b).decode().rstrip("=")
_unb64 = lambda s: base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def make_token(user):
    body = json.dumps({"uid": user["id"], "v": user["session_version"],
                       "exp": int(time.time()) + TOKEN_DAYS * 86400}).encode()
    return _b64(body) + "." + _b64(hmac.new(SECRET, body, hashlib.sha256).digest())


def current_user(authorization):
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Sign in first.")
    try:
        b, sig = authorization.split(" ", 1)[1].strip().split(".", 1)
        body = _unb64(b)
        if not hmac.compare_digest(_unb64(sig), hmac.new(SECRET, body, hashlib.sha256).digest()):
            raise ValueError
        data = json.loads(body)
        if data["exp"] < time.time():
            raise ValueError
    except Exception:
        raise HTTPException(401, "Your session has expired. Please sign in again.")
    u = query("SELECT * FROM public_users WHERE id = %s", (data["uid"],), one=True)
    if not u or u["status"] != "active" or u["session_version"] != data.get("v"):
        raise HTTPException(401, "Your session has expired. Please sign in again.")
    return u


def public_user(u):
    return {"id": u["id"], "firstName": u["first_name"], "lastName": u["last_name"],
            "name": f'{u["first_name"]} {u["last_name"]}', "email": u["email"], "phone": u["phone"],
            "organisation": u["organisation"],
            "createdAt": u["created_at"].isoformat() if u.get("created_at") else None}
