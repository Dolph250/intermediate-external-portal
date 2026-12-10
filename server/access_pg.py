"""Which PostGIS database holds a dataset, connecting to it, and explaining connection problems.
Moved from access_api.py."""
import os
import requests
import sys
import time
from fastapi import HTTPException
from access_api import OM, OM_TOKEN, PG, _env_for, _service_cache

# Defined further down access_api.py (or in a later section); access_api fills these in
# (see _wire there), so they are the same objects access_api itself uses.
LATE = ('load', 'pgdb', 'save')
load = None
pgdb = None
save = None

# The names this section defines; access_api re-exports them (access_api.<name> works).
__all__ = (
    'pg_target', 'is_postgres', 'where_text', '_db_found', '_find_database', 'pg_connect', 'diagnose',
    'note_issue',
)


def pg_target(fqn=None):
    """Where a table's rows live, worked out from its catalogue name
    service.database.schema.table:

      database  the second part of the name (each table is read from its own database)
      host/port PG_HOST_<SERVICE> / PG_PORT_<SERVICE> if set, otherwise the OpenMetadata
                service connection, otherwise PG_HOST / PG_PORT
      user      PG_USER_<SERVICE>, otherwise PG_USER, otherwise the OpenMetadata username
      password  PG_PASSWORD_<SERVICE>, otherwise PG_PASSWORD (OpenMetadata never
                returns passwords)
    So one PG_PASSWORD is enough when every service uses the same login."""
    parts = (fqn or "").split(".")
    service = parts[0] if len(parts) >= 4 else None
    target = dict(PG)
    target["serviceType"] = None
    if len(parts) >= 4:
        target["dbname"] = parts[1]
    if service:
        if service not in _service_cache:
            conf = {}
            try:
                r = requests.get(f"{OM}/services/databaseServices/name/{service}", timeout=20,
                                 headers={"Authorization": f"Bearer {OM_TOKEN}"})
                if r.ok:
                    conf = ((r.json().get("connection") or {}).get("config") or {})
            except requests.RequestException:
                pass
            _service_cache[service] = conf
        conf = _service_cache[service]
        target["serviceType"] = conf.get("type")
        host_port = conf.get("hostPort") or ""
        if host_port:
            host, _, port = host_port.rpartition(":") if ":" in host_port else (host_port, "", "")
            # OpenMetadata in Docker reaches the PC as host.docker.internal; from the PC it is localhost
            if host in ("host.docker.internal", "docker.for.win.localhost"):
                host = "127.0.0.1"
            target["host"] = host or target["host"]
            if port.isdigit():
                target["port"] = int(port)
        # The login must match the password, which always comes from these settings,
        # so a PG_USER you set wins over the username stored in OpenMetadata.
        if conf.get("username") and not os.environ.get("PG_USER"):
            target["user"] = conf["username"]
        for key, field, cast in (("HOST", "host", str), ("PORT", "port", int),
                                 ("USER", "user", str), ("PASSWORD", "password", str),
                                 ("DB", "dbname", str)):
            v = _env_for(service, key)
            if v:
                target[field] = cast(v)
    return target


def is_postgres(fqn):
    """False when OpenMetadata says the table's service is not PostgreSQL (e.g. ArcGIS Online)."""
    kind = pg_target(fqn).get("serviceType")
    return not kind or kind.lower() in ("postgres", "postgresql", "postgis")


def where_text(fqn, schema, name):
    """Human description of where a table was looked for (for error messages)."""
    pg = pg_target(fqn)
    kind = pg.get("serviceType")
    if kind and kind.lower() not in ("postgres", "postgresql", "postgis"):
        return (f"{name} comes from a {kind} source, not PostgreSQL. Data from that source can only "
                "be downloaded when the table has its ArcGIS item id (custom property agolItemId) set "
                "in OpenMetadata.")
    return (f"{name} was not found in schema \"{schema}\" of database \"{pg['dbname']}\" on "
            f"{pg['host']}:{pg['port']} (user {pg['user']}). Check that this login can read it, or set "
            f"PG_HOST_/PG_PORT_/PG_USER_/PG_PASSWORD_<SERVICE> for this service.")


_db_found = {}                               # fqn -> database that really holds the table


def _find_database(pg, fqn):
    """The catalogue names a database this PostgreSQL does not have (e.g. "gisdb" when the data
    was loaded into "gisdb_2024"): look in every database of the server for schema.table."""
    if fqn in _db_found:
        return _db_found[fqn]
    parts = (fqn or "").split(".")
    schema, name = (parts[-2], parts[-1]) if len(parts) >= 4 else ("public", parts[-1] if parts else "")
    names = []
    for start in (PG["dbname"], "postgres"):
        try:
            conn = pgdb.connect(dict(pg, dbname=start), readonly=True, timeout=20)
        except Exception:                                   # noqa: BLE001
            continue
        try:
            cur = conn.cursor()
            cur.execute("SELECT datname FROM pg_database WHERE NOT datistemplate AND datallowconn ORDER BY datname")
            names = [r[0] for r in cur.fetchall()]
        finally:
            conn.close()
        break
    want = [PG["dbname"]] + sorted(names, key=lambda n: (not n.startswith(pg["dbname"]), n))
    for db in dict.fromkeys(want):
        try:
            conn = pgdb.connect(dict(pg, dbname=db), readonly=True, timeout=20)
        except Exception:                                   # noqa: BLE001
            continue
        try:
            cur = conn.cursor()
            cur.execute("SELECT to_regclass(%s)::text", (f'"{schema}"."{name}"',))
            if cur.fetchone()[0]:
                print(f"[data] database \"{pg['dbname']}\" (from the catalogue) does not exist here; "
                      f"{schema}.{name} found in \"{db}\"", file=sys.stderr)
                _db_found[fqn] = db
                return db
        finally:
            conn.close()
    _db_found[fqn] = None
    return None


def pg_connect(fqn=None):
    """A read-only connection to the database that holds `fqn`
    (psycopg2, or pg8000 where Windows blocks psycopg2's DLL; see pgdb.py).
    OpenMetadata often stores a Docker-only host name (e.g. "postgres" or "db"); when that
    can't be reached from this PC, PG_HOST / PG_PORT are tried instead."""
    pg = pg_target(fqn)
    if not pg["password"]:
        raise HTTPException(500, "PG_PASSWORD is not set on this service.")
    if fqn and _db_found.get(fqn):
        pg = dict(pg, dbname=_db_found[fqn])
    try:
        return pgdb.connect(pg, readonly=True, timeout=20)
    except ImportError:
        raise HTTPException(500, "No PostgreSQL driver could be loaded. Run: pip install pg8000")
    except Exception as first:
        if fqn and "does not exist" in str(first) and "database" in str(first):
            db = _find_database(pg, fqn)
            if db:
                return pgdb.connect(dict(pg, dbname=db), readonly=True, timeout=20)
            raise HTTPException(404, f"The database \"{pg['dbname']}\" named in the catalogue for {fqn} does not "
                                     "exist on this PostgreSQL, and no other database has this table. Set "
                                     "PG_DB_<SERVICE> in run_all.bat to the database that holds it.")
        tried, last = {(pg["host"], int(pg["port"]))}, first
        for host, port in ((PG["host"], PG["port"]), (PG["host"], pg["port"]), ("localhost", pg["port"])):
            if (host, int(port)) in tried:
                continue
            tried.add((host, int(port)))
            try:
                conn = pgdb.connect(dict(pg, host=host, port=int(port)), readonly=True, timeout=20)
            except Exception as e:
                last = e
                continue
            print(f"[data] {pg['host']}:{pg['port']} (from OpenMetadata) not reachable; used "
                  f"{host}:{port} instead", file=sys.stderr)
            return conn
        raise last


def diagnose(conn, fqn, schema, name):
    """Why a table can't be read: missing, or this login has no SELECT permission."""
    pg = pg_target(fqn)
    try:
        cur = conn.cursor()
        cur.execute("SELECT to_regclass(%s)::text", (f'"{schema}"."{name}"',))
        exists = cur.fetchone()[0]
        if not exists:
            cur.execute("""SELECT table_schema FROM information_schema.tables WHERE lower(table_name)=lower(%s)""",
                        (name,))
            other = [x[0] for x in cur.fetchall()]
            return (f'{schema}.{name} does not exist in database "{pg["dbname"]}" on {pg["host"]}:{pg["port"]}'
                    + (f"; found it in schema(s): {', '.join(other)}" if other else
                       ". Check that OpenMetadata points this service at the right database"))
        cur.execute("SELECT has_table_privilege(current_user, %s, 'SELECT')", (exists,))
        if not cur.fetchone()[0]:
            return (f'login "{pg["user"]}" has no permission to read {schema}.{name}. As the table owner '
                    f'(e.g. postgres), run in database "{pg["dbname"]}":  '
                    f'GRANT USAGE ON SCHEMA "{schema}" TO {pg["user"]}; '
                    f'GRANT SELECT ON ALL TABLES IN SCHEMA "{schema}" TO {pg["user"]};')
    except Exception as e:
        return f"{type(e).__name__}: {e}"
    return where_text(fqn, schema, name)


def note_issue(rid, fqn, msg):
    """Keep the last download problem on the request so the admin sees it in Data access."""
    try:
        db = load()
        for x in db["requests"]:
            if x["id"] == rid:
                issues = x.get("packageIssues") or {}
                if msg:
                    issues[fqn] = {"error": msg[:600], "at": time.strftime("%Y-%m-%d %H:%M")}
                else:
                    issues.pop(fqn, None)
                x["packageIssues"] = issues
                save(db)
                return
    except Exception as e:
        print("[package] could not save the issue on the request:", e, file=sys.stderr)
