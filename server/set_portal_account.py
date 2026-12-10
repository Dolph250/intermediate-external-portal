r"""
set_portal_account.py - create or reset an external data portal account (public_users).

Put this file in  D:\archive\RSA_Interns\rsa_external_portal-main\server  and run there:
    D:\archive\RSA_Interns\datagovernance-rsa-main\.venv\Scripts\python set_portal_account.py

It reads the database setting (PUBLIC_DB_URL) from run_all.bat itself, so you never paste the
database password. It asks for the new password without showing it on screen.
"""
import rwanda_time  # noqa: F401  (first: every time below is Rwanda time)
import getpass
import os
import re
import sys

EMAIL = "ibyishakaeric4@gmail.com"
FIRST, LAST = "Eric", "IBYISHAKA"
RUN_ALL = r"D:\archive\RSA_Interns\datagovernance-rsa-main\run_all.bat"


def _bat_settings(path):
    """The "set NAME=value" lines of a .bat file, with %OTHER% and %% expanded like cmd does."""
    env = {}
    try:
        lines = open(path, encoding="utf-8", errors="ignore").read().splitlines()
    except OSError:
        return env
    for line in lines:
        m = re.match(r'\s*set\s+"?([A-Za-z_][A-Za-z0-9_]*)=(.*?)"?\s*$', line, re.I)
        if not m:
            continue
        val = m.group(2).replace("%%", "\0")
        val = re.sub(r"%([A-Za-z_][A-Za-z0-9_]*)%",
                     lambda x: env.get(x.group(1).upper(), os.environ.get(x.group(1), "")), val)
        env[m.group(1).upper()] = val.replace("\0", "%").replace("^", "")
    return env


def _env_file():
    path = os.path.expanduser(os.environ.get("GEOHUB_ENV", "~/.geohub.env"))
    out = {}
    try:
        for raw in open(path, encoding="utf-8", errors="ignore"):
            line = raw.strip()
            if "=" in line and not line.startswith("#"):
                k, v = line.split("=", 1)
                out[k.strip().removeprefix("export ").strip().upper()] = v.strip().strip("'\"")
    except OSError:
        pass
    return out


def db_url_from_run_all():
    """Try every place the portal can take its database setting from; keep the one that connects."""
    here = os.path.dirname(os.path.abspath(__file__))
    sources = [("this window", os.environ.get("PUBLIC_DB_URL")),
               ("run_all.bat", _bat_settings(RUN_ALL).get("PUBLIC_DB_URL")),
               ("run_public_api.bat", _bat_settings(os.path.join(here, "run_public_api.bat")).get("PUBLIC_DB_URL")),
               ("~/.geohub.env", _env_file().get("PUBLIC_DB_URL"))]
    sys.path.insert(0, here)
    import pgdb
    tried = []
    for name, url in sources:
        if not url or url in tried:
            continue
        tried.append(url)
        try:
            pgdb.connect(url, timeout=10).close()
            os.environ["PUBLIC_DB_URL"] = url
            print(f"Database: using the setting from {name}.")
            return
        except Exception as e:
            print(f"Database setting from {name} did not connect ({type(e).__name__}).")
    sys.exit("No database setting worked. Is PostgreSQL running, and is PUBLIC_DB_URL in run_all.bat "
             "the one the portal uses?")


def main():
    db_url_from_run_all()
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import public_api as p

    while True:
        email = (input(f"Email (press Enter for {EMAIL}): ").strip() or EMAIL).lower()
        if re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email):
            break
        print("That is not an email address. Press Enter to keep the one shown.")
    while True:
        pw = getpass.getpass("New password (not shown): ")
        if not p.password_ok(pw):
            print("Use 8-64 characters with an uppercase letter, a lowercase letter, a number and a special character.")
            continue
        if getpass.getpass("Type it again: ") != pw:
            print("The two passwords don't match.")
            continue
        break

    have = p.query("SELECT id FROM public_users WHERE lower(email) = %s", (email,), one=True)
    if have:
        p.query("UPDATE public_users SET password_hash = %s, status = 'active', "
                "session_version = session_version + 1 WHERE id = %s",
                (p.hash_password(pw), have["id"]))
        print(f"Password changed for {email}. Sign in on the data portal with it.")
    else:
        phone = input("Phone, e.g. +250788123456: ").strip().replace(" ", "")
        import secrets
        p.query("""INSERT INTO public_users (id, first_name, last_name, email, phone, organisation, password_hash)
                   VALUES (%s, %s, %s, %s, %s, %s, %s)""",
                (secrets.token_hex(12), FIRST, LAST, email, phone, "Rwanda Space Agency", p.hash_password(pw)))
        print(f"Account created for {email}. Sign in on the data portal with it.")


if __name__ == "__main__":
    main()
