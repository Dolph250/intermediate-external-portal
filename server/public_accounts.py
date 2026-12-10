"""Visitor accounts of the public portal: sign-up with an emailed code, sign-in, profile,
change password, forgot / reset password. A FastAPI router included by public_api.py at the same
place as before, so the routes and their order are unchanged."""
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import sys
import time

from fastapi import APIRouter, Body, Header, HTTPException

from background import later
from portal_auth import (SECRET, _b64, _unb64, check_password, current_user, hash_password, make_token,
                         password_ok, public_user)
from portal_db import query

try:
    import mailer
except Exception:  # pragma: no cover  - same rule as public_api.py: no mailer, codes are printed
    mailer = None

router = APIRouter()


# ================================================================== accounts
_fails = {}


SIGNUP_CODE_DIGITS = max(4, min(8, int(os.environ.get("SIGNUP_CODE_DIGITS", "6"))))
SIGNUP_CODE_MINUTES = int(os.environ.get("SIGNUP_CODE_MINUTES", "10"))
SIGNUP_RESEND_SECONDS = int(os.environ.get("SIGNUP_RESEND_SECONDS", "60"))
SIGNUP_MAX_TRIES = 5          # wrong codes before the code is cancelled
SIGNUP_MAX_SENDS = 5          # codes per email address per sign-up


def _signup_form(payload):
    """The sign-up form, checked. Returns the clean values or raises 400 / 409."""
    first = (payload.get("firstName") or "").strip()
    last = (payload.get("lastName") or "").strip()
    email = (payload.get("email") or "").strip().lower()
    phone = re.sub(r"[\s-]", "", payload.get("phone") or "")
    org = (payload.get("organisation") or "").strip() or None
    pw = payload.get("password") or ""
    if not first or not last:
        raise HTTPException(400, "Enter your first and last name.")
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email) or len(email) > 254:
        raise HTTPException(400, "Enter a valid email address.")
    if not re.match(r"^\+?\d{9,15}$", phone):
        raise HTTPException(400, "Enter a valid phone number, e.g. +250788123456.")
    if not password_ok(pw):
        raise HTTPException(400, "Use 8-64 characters with an uppercase letter, a lowercase letter, "
                                 "a number and a special character.")
    if query("SELECT 1 AS x FROM public_users WHERE lower(email) = %s", (email,), one=True):
        raise HTTPException(409, "An account with this email already exists. Sign in instead.")
    return dict(first=first[:80], last=last[:80], email=email, phone=phone, org=(org or "")[:160] or None, pw=pw)


def _code_hash(email, code):
    return hmac.new(SECRET.encode() if isinstance(SECRET, str) else SECRET,
                    f"signup|{email}|{code}".encode(), hashlib.sha256).hexdigest()


def _send_code(email, first, code):
    """Email the code. Without a mail server (a PC test) it is printed in the API window."""
    if not mailer:
        print(f"[auth] sign-up code for {email}: {code}", file=sys.stderr)
        return
    spaced = " ".join(code)
    mailer.send(email, f"Rwanda Space Agency: your verification code {code}",
                f"Hello {first},\n\nYour Geospatial Data Portal verification code is: {code}\n\n"
                f"Enter it on the sign-up page to create your account. It works for {SIGNUP_CODE_MINUTES} minutes.\n\n"
                "If you did not try to create an account, ignore this email: nothing is created without the code.\n",
                mailer._wrap("Verify your email",
                             f"<p>Hello {html.escape(first)},</p><p>Enter this code on the sign-up page to create "
                             "your Geospatial Data Portal account:</p>"
                             f"<p style=\"font-size:30px;font-weight:700;letter-spacing:10px;color:#0B4F79;margin:18px 0\">{spaced}</p>"
                             f"<p style=\"color:#55636F;font-size:13px\">The code works for {SIGNUP_CODE_MINUTES} minutes. "
                             "If you did not try to create an account, ignore this email: nothing is created "
                             "without the code.</p>"))


def _new_code():
    return "".join(str(secrets.randbelow(10)) for _ in range(SIGNUP_CODE_DIGITS))


def _pending_info(email, row=None):
    return {"verify": True, "email": email, "digits": SIGNUP_CODE_DIGITS, "minutes": SIGNUP_CODE_MINUTES,
            "resendIn": SIGNUP_RESEND_SECONDS}


@router.post("/auth/signup")
@router.post("/auth/signup/start")
def signup(payload: dict = Body(...)):
    """Step 1 of 2: check the form and email a code. The account is created by /auth/signup/verify,
    so nobody can open an account with an email address they cannot read."""
    f = _signup_form(payload)
    old = query("SELECT sends, sent_at FROM pending_signups WHERE email = %s", (f["email"],), one=True)
    if old:
        wait = query("SELECT EXTRACT(EPOCH FROM (now() - sent_at)) AS s FROM pending_signups WHERE email = %s",
                     (f["email"],), one=True)
        if wait and float(wait["s"]) < SIGNUP_RESEND_SECONDS:
            raise HTTPException(429, f"A code was just sent to {f['email']}. Wait a minute before asking for another.")
        if int(old["sends"]) >= SIGNUP_MAX_SENDS and float(wait["s"]) < 3600:
            raise HTTPException(429, "Too many codes were sent to this address. Try again in an hour.")
    code = _new_code()
    sends = 1 if not old or float(wait["s"]) >= 3600 else int(old["sends"]) + 1
    query("""INSERT INTO pending_signups (email, first_name, last_name, phone, organisation, password_hash,
                                         code_hash, expires_at, attempts, sends, sent_at)
             VALUES (%s, %s, %s, %s, %s, %s, %s, now() + (%s * interval '1 minute'), 0, %s, now())
             ON CONFLICT (email) DO UPDATE SET first_name = EXCLUDED.first_name, last_name = EXCLUDED.last_name,
                 phone = EXCLUDED.phone, organisation = EXCLUDED.organisation, password_hash = EXCLUDED.password_hash,
                 code_hash = EXCLUDED.code_hash, expires_at = EXCLUDED.expires_at, attempts = 0,
                 sends = EXCLUDED.sends, sent_at = now()""",
          (f["email"], f["first"], f["last"], f["phone"], f["org"], hash_password(f["pw"]),
           _code_hash(f["email"], code), SIGNUP_CODE_MINUTES, sends))
    _send_code(f["email"], f["first"], code)
    return _pending_info(f["email"])


@router.post("/auth/signup/resend")
def signup_resend(payload: dict = Body(...)):
    """A new code for a sign-up in progress (the old one stops working)."""
    email = (payload.get("email") or "").strip().lower()
    p = query("SELECT *, EXTRACT(EPOCH FROM (now() - sent_at)) AS age FROM pending_signups WHERE email = %s",
              (email,), one=True)
    if not p:
        raise HTTPException(404, "This sign-up has expired. Fill in the form again.")
    if float(p["age"]) < SIGNUP_RESEND_SECONDS:
        raise HTTPException(429, f"Wait {int(SIGNUP_RESEND_SECONDS - float(p['age'])) + 1} seconds before asking for a new code.")
    if int(p["sends"]) >= SIGNUP_MAX_SENDS and float(p["age"]) < 3600:
        raise HTTPException(429, "Too many codes were sent to this address. Try again in an hour.")
    code = _new_code()
    query("""UPDATE pending_signups SET code_hash = %s, expires_at = now() + (%s * interval '1 minute'),
             attempts = 0, sends = sends + 1, sent_at = now() WHERE email = %s""",
          (_code_hash(email, code), SIGNUP_CODE_MINUTES, email))
    _send_code(email, p["first_name"], code)
    return _pending_info(email)


@router.post("/auth/signup/verify")
def signup_verify(payload: dict = Body(...)):
    """Step 2 of 2: the right code creates the account and signs the visitor in."""
    email = (payload.get("email") or "").strip().lower()
    code = re.sub(r"\D", "", str(payload.get("code") or ""))
    p = query("SELECT *, (expires_at < now()) AS expired FROM pending_signups WHERE email = %s", (email,), one=True)
    if not p:
        raise HTTPException(404, "This sign-up has expired. Fill in the form again.")
    if p["expired"]:
        raise HTTPException(410, "This code has expired. Ask for a new code.")
    if int(p["attempts"]) >= SIGNUP_MAX_TRIES:
        raise HTTPException(429, "Too many wrong codes. Ask for a new code.")
    if len(code) != SIGNUP_CODE_DIGITS or not hmac.compare_digest(_code_hash(email, code), p["code_hash"]):
        query("UPDATE pending_signups SET attempts = attempts + 1 WHERE email = %s", (email,))
        left = SIGNUP_MAX_TRIES - int(p["attempts"]) - 1
        raise HTTPException(400, "That code is not correct." + (f" {left} attempt(s) left." if left > 0
                                                                  else " Ask for a new code."))
    if query("SELECT 1 AS x FROM public_users WHERE lower(email) = %s", (email,), one=True):
        query("DELETE FROM pending_signups WHERE email = %s", (email,))
        raise HTTPException(409, "An account with this email already exists. Sign in instead.")
    uid = secrets.token_hex(12)
    query("""INSERT INTO public_users (id, first_name, last_name, email, phone, organisation, password_hash)
             VALUES (%s, %s, %s, %s, %s, %s, %s)""",
          (uid, p["first_name"], p["last_name"], email, p["phone"], p["organisation"], p["password_hash"]))
    query("DELETE FROM pending_signups WHERE email = %s", (email,))
    query("DELETE FROM pending_signups WHERE expires_at < now() - interval '1 day'")   # tidy old ones
    u = query("SELECT * FROM public_users WHERE id = %s", (uid,), one=True)
    if mailer:                                   # in the background: a slow mail server never delays sign-up
        later(mailer.send, email, "Welcome to the RSA Geospatial Data Portal",
               f"Hello {p['first_name']},\n\nYour account is ready. Browse datasets and request access from "
               "any dataset page; you will be emailed when a request is approved.\n")
    return {"token": make_token(u), "user": public_user(u)}


@router.post("/auth/login")
def login(payload: dict = Body(...)):
    email = (payload.get("email") or "").strip().lower()
    pw = payload.get("password") or ""
    count, until = _fails.get(email, [0, 0])
    if until > time.time():
        raise HTTPException(429, "Too many attempts. Try again in a few minutes.")
    u = query("SELECT * FROM public_users WHERE lower(email) = %s", (email,), one=True)
    if not u or not check_password(pw, u["password_hash"]):
        count += 1
        _fails[email] = [0, time.time() + 900] if count >= 5 else [count, 0]
        raise HTTPException(401, "Incorrect email or password.")
    if u["status"] != "active":
        raise HTTPException(403, "This account is disabled. Contact info@space.gov.rw.")
    _fails.pop(email, None)
    query("UPDATE public_users SET last_login_at = now() WHERE id = %s", (u["id"],))
    return {"token": make_token(u), "user": public_user(u)}


@router.get("/auth/me")
def me(authorization: str = Header(default="")):
    return public_user(current_user(authorization))


@router.post("/auth/change-password")
def change_password(payload: dict = Body(...), authorization: str = Header(default="")):
    u = current_user(authorization)
    if not check_password(payload.get("currentPassword") or "", u["password_hash"]):
        raise HTTPException(400, "Your current password is not correct.")
    new = payload.get("newPassword") or ""
    if not password_ok(new):
        raise HTTPException(400, "Use 8-64 characters with an uppercase letter, a lowercase letter, "
                                 "a number and a special character.")
    query("UPDATE public_users SET password_hash = %s, session_version = session_version + 1 WHERE id = %s",
          (hash_password(new), u["id"]))
    u = query("SELECT * FROM public_users WHERE id = %s", (u["id"],), one=True)
    return {"token": make_token(u)}


# ================================================================== forgot password
RESET_MINUTES = int(os.environ.get("PASSWORD_RESET_MINUTES", "60"))
_reset_asks = {}                                   # email -> [times of recent requests]


def _portal_url():
    """Where reset links point. Taken from the server settings, never from the browser,
    so nobody can make the email link to another site."""
    return (os.environ.get("PUBLIC_PORTAL_URL") or "http://localhost:5180/rsa-data-portal").rstrip("/")


def _pw_fingerprint(u):
    """Changes whenever the password changes, so a reset link works only once."""
    return hashlib.sha256((u["password_hash"] + str(u["session_version"])).encode()).hexdigest()[:16]


def make_reset_token(u):
    body = json.dumps({"k": "reset", "uid": u["id"], "f": _pw_fingerprint(u),
                       "exp": int(time.time()) + RESET_MINUTES * 60}).encode()
    return _b64(body) + "." + _b64(hmac.new(SECRET, body, hashlib.sha256).digest())


def read_reset_token(token):
    """The account behind a reset link, or None (bad, expired or already used)."""
    try:
        b, sig = (token or "").strip().split(".", 1)
        body = _unb64(b)
        if not hmac.compare_digest(_unb64(sig), hmac.new(SECRET, body, hashlib.sha256).digest()):
            return None
        data = json.loads(body)
        if data.get("k") != "reset" or data.get("exp", 0) < time.time():
            return None
    except Exception:
        return None
    u = query("SELECT * FROM public_users WHERE id = %s", (data.get("uid"),), one=True)
    if not u or u["status"] != "active" or not hmac.compare_digest(_pw_fingerprint(u), data.get("f", "")):
        return None
    return u


def _mask(email):
    name, _, domain = email.partition("@")
    return (name[:2] + "*" * max(1, len(name) - 2)) + "@" + domain


@router.post("/auth/forgot-password")
def forgot_password(payload: dict = Body(...)):
    """Always the same answer, so the form can't be used to find out who has an account."""
    email = (payload.get("email") or "").strip().lower()
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        raise HTTPException(400, "Enter a valid email address.")
    answer = {"status": "sent", "minutes": RESET_MINUTES,
              "message": "If an account uses this email, a link to set a new password is on its way."}
    now = time.time()
    recent = [t for t in _reset_asks.get(email, []) if now - t < 900]
    if len(recent) >= 3:                                 # 3 emails per 15 minutes is plenty
        return answer
    _reset_asks[email] = recent + [now]
    u = query("SELECT * FROM public_users WHERE lower(email) = %s", (email,), one=True)
    if not u or u["status"] != "active":
        return answer
    link = f"{_portal_url()}/reset-password?token={make_reset_token(u)}"
    if not mailer:
        print(f"[auth] password reset link for {email}: {link}", file=sys.stderr)
        return answer
    import html as _html
    mailer.send(u["email"], "Rwanda Space Agency: set a new password",
                f"Hello {u['first_name']},\n\nSomeone (hopefully you) asked to reset the password of your "
                "Geospatial Data Portal account.\n\nSet a new password here (the link works for "
                f"{RESET_MINUTES} minutes and only once):\n{link}\n\n"
                "If you did not ask for this, ignore this email: your password stays the same.\n",
                mailer._wrap("Set a new password",
                             f"<p>Hello {_html.escape(u['first_name'])},</p>"
                             "<p>Someone (hopefully you) asked to reset the password of your Geospatial Data "
                             "Portal account.</p>" + mailer._button(link, "Set a new password")
                             + f"<p style=\"color:#55636F;font-size:13px\">The link works for {RESET_MINUTES} "
                             "minutes and only once. If you did not ask for this, ignore this email: your "
                             "password stays the same.</p>"))
    return answer


@router.get("/auth/reset-password")
def check_reset_link(token: str = ""):
    """Lets the page say straight away when a link has expired or was already used."""
    u = read_reset_token(token)
    return {"valid": bool(u), "email": _mask(u["email"]) if u else None}


@router.post("/auth/reset-password")
def reset_password(payload: dict = Body(...)):
    u = read_reset_token(payload.get("token"))
    if not u:
        raise HTTPException(400, "This link has expired or was already used. Ask for a new one.")
    new = payload.get("password") or ""
    if not password_ok(new):
        raise HTTPException(400, "Use 8-64 characters with an uppercase letter, a lowercase letter, "
                                 "a number and a special character.")
    query("UPDATE public_users SET password_hash = %s, session_version = session_version + 1 WHERE id = %s",
          (hash_password(new), u["id"]))                # also signs the account out everywhere
    _fails.pop(u["email"].lower(), None)                 # lift a lock-out from wrong passwords
    if mailer:
        mailer.send(u["email"], "Rwanda Space Agency: your password was changed",
                    f"Hello {u['first_name']},\n\nThe password of your Geospatial Data Portal account was "
                    "just changed. If this was not you, contact info@space.gov.rw right away.\n")
    return {"status": "changed", "email": u["email"]}
