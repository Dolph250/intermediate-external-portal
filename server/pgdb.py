"""
pgdb.py - one way to open a PostgreSQL connection, whatever the PC allows.

psycopg2 is used when it loads. Where Windows blocks its compiled DLL (Smart App
Control: "An Application Control policy has blocked this file"), pg8000, a
pure-Python driver, is used instead (pip install pg8000). Both take the same SQL
with %s parameters; rows() turns either driver's result into dicts.

    conn = connect({"host": ..., "port": 5432, "dbname": ..., "user": ..., "password": ...})
    conn = connect("postgresql://user:pass@host:5432/db")      # or "dbname=x user=y host=z"
"""
from urllib.parse import unquote, urlparse


def parse_dsn(dsn):
    """'postgresql://u:p@h:5432/db' or 'dbname=db user=u password=p host=h port=5432' -> dict."""
    if isinstance(dsn, dict):
        return dict(dsn)
    dsn = (dsn or "").strip()
    if dsn.startswith(("postgres://", "postgresql://")):
        u = urlparse(dsn)
        return {"host": u.hostname or "localhost", "port": u.port or 5432,
                "dbname": unquote((u.path or "/").lstrip("/")) or "postgres",
                "user": unquote(u.username or ""), "password": unquote(u.password or "")}
    out = {}
    for part in dsn.split():
        if "=" in part:
            k, v = part.split("=", 1)
            out[{"database": "dbname"}.get(k, k)] = v.strip("'\"")
    out.setdefault("host", "localhost")
    out["port"] = int(out.get("port") or 5432)
    return out


def connect(cfg, readonly=False, timeout=10):
    """An autocommit connection; read-only when asked."""
    c = parse_dsn(cfg)
    try:
        import psycopg2
        conn = psycopg2.connect(host=c.get("host"), port=c.get("port"), dbname=c.get("dbname"),
                                user=c.get("user"), password=c.get("password"),
                                connect_timeout=timeout)
        conn.set_session(readonly=readonly, autocommit=True)
        return conn
    except ImportError:
        pass
    import pg8000.dbapi                       # pip install pg8000
    conn = pg8000.dbapi.connect(host=c.get("host"), port=int(c.get("port") or 5432),
                                database=c.get("dbname"), user=c.get("user"),
                                password=c.get("password"), timeout=timeout)
    conn.autocommit = True
    if readonly:
        cur = conn.cursor()
        cur.execute("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
        cur.close()
    return conn


def rows(cur):
    """The cursor's result as a list of dicts (column name -> value)."""
    if cur.description is None:
        return []
    names = [d[0] for d in cur.description]
    return [dict(zip(names, r)) for r in cur.fetchall()]


def run_script(conn, sql):
    """Run a .sql file's statements one by one (pg8000 takes one statement per call)."""
    cur = conn.cursor()
    stmt = []
    for line in sql.splitlines():
        if line.strip().startswith("--"):
            continue
        stmt.append(line)
        if line.rstrip().endswith(";"):
            text = "\n".join(stmt).strip()
            if text.strip(";").strip():
                cur.execute(text)
            stmt = []
    if "\n".join(stmt).strip():
        cur.execute("\n".join(stmt))
    cur.close()
