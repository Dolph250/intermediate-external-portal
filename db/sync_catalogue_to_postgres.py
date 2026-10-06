#!/usr/bin/env python3
"""
sync_catalogue_to_postgres.py - copy what you catalogued in Collate back into PostgreSQL.

Collate keeps descriptions in its own store; ingest_gisdb.py copies Postgres -> Collate,
but nothing goes the other way. This writes Collate's table and column descriptions
into the database as COMMENTs, so pgAdmin, QGIS, DBeaver, psql (\\d+) and the next
ingestion all show the same text.

    python sync_catalogue_to_postgres.py                 # dry run: shows what would change
    python sync_catalogue_to_postgres.py --apply         # writes the comments
    python sync_catalogue_to_postgres.py --tables power_lv_rw towers_rw --apply

Reads D:\\dbinfra\\collate\\.env (or the environment):
    COLLATE_HOST, COLLATE_TOKEN          Collate
    COLLATE_SCHEMA                       default rsa_gisdb.gisdb.public
    PG_HOST, PG_PORT, PG_DB, PG_USER, PG_PASSWORD   the database to update
                                         (needs a role that owns the tables, e.g. postgres)
"""
import argparse
import html
import os
import re
import sys
from pathlib import Path

import psycopg2
import requests
from psycopg2 import sql


def load_env():
    for f in (Path.cwd() / ".env", Path(__file__).with_name(".env")):
        if f.exists():
            for line in f.read_text(encoding="utf-8").splitlines():
                if "=" in line and not line.strip().startswith("#"):
                    k, v = line.split("=", 1)
                    os.environ.setdefault(k.strip(), v.strip().strip('"'))


def plain(text):
    s = html.unescape(html.unescape(text or ""))
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
    s = re.sub(r"</p>\s*<p>", "\n\n", s, flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    return s.strip()


def collate_tables(host, token, schema, only):
    api = host.rstrip("/") + "/api/v1"
    out, after = [], None
    while True:
        params = {"databaseSchema": schema, "limit": 100, "fields": "columns"}
        if after:
            params["after"] = after
        r = requests.get(f"{api}/tables", params=params, timeout=60,
                         headers={"Authorization": f"Bearer {token}"})
        r.raise_for_status()
        page = r.json()
        out += [t for t in page.get("data", []) if not only or t["name"] in only]
        after = page.get("paging", {}).get("after")
        if not after:
            return out


def main():
    load_env()
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--apply", action="store_true", help="write the comments (default: dry run)")
    ap.add_argument("--tables", nargs="*", help="only these tables")
    a = ap.parse_args()

    host = os.environ.get("COLLATE_HOST") or sys.exit("Set COLLATE_HOST")
    token = os.environ.get("COLLATE_TOKEN") or sys.exit("Set COLLATE_TOKEN")
    schema_fqn = os.environ.get("COLLATE_SCHEMA", "rsa_gisdb.gisdb.public")
    pg_schema = schema_fqn.split(".")[-1]

    tables = collate_tables(host, token, schema_fqn, set(a.tables or []))
    conn = psycopg2.connect(host=os.environ.get("PG_HOST", "localhost"), port=os.environ.get("PG_PORT", "5432"),
                            dbname=os.environ.get("PG_DB", "gisdb"), user=os.environ.get("PG_USER", "postgres"),
                            password=os.environ.get("PG_PASSWORD", ""))
    conn.autocommit = False
    cur = conn.cursor()

    def current(table, column=None):
        if column is None:
            cur.execute("SELECT obj_description(to_regclass(%s), 'pg_class')", (f'{pg_schema}."{table}"',))
        else:
            cur.execute("""SELECT col_description(c.oid, a.attnum) FROM pg_class c
                           JOIN pg_namespace n ON n.oid = c.relnamespace
                           JOIN pg_attribute a ON a.attrelid = c.oid
                           WHERE n.nspname = %s AND c.relname = %s AND a.attname = %s""",
                        (pg_schema, table, column))
        row = cur.fetchone()
        return (row[0] if row else None) or ""

    changes = skipped = 0
    for t in tables:
        name = t["name"]
        cur.execute("SELECT to_regclass(%s)", (f'{pg_schema}."{name}"',))
        if cur.fetchone()[0] is None:
            print(f"  - {name}: not in this database, skipped")
            skipped += 1
            continue
        want = plain(t.get("description"))
        if want and want != current(name):
            print(f"  ~ {name}: table description")
            changes += 1
            cur.execute(sql.SQL("COMMENT ON TABLE {}.{} IS %s").format(
                sql.Identifier(pg_schema), sql.Identifier(name)), (want,))
        for c in t.get("columns") or []:
            want = plain(c.get("description"))
            if want and want != current(name, c["name"]):
                print(f"  ~ {name}.{c['name']}")
                changes += 1
                cur.execute(sql.SQL("COMMENT ON COLUMN {}.{}.{} IS %s").format(
                    sql.Identifier(pg_schema), sql.Identifier(name), sql.Identifier(c["name"])), (want,))

    if a.apply:
        conn.commit()
        print(f"\nWrote {changes} comment(s) to {os.environ.get('PG_DB', 'gisdb')}.{pg_schema}"
              f" ({skipped} table(s) not in this database).")
    else:
        conn.rollback()
        print(f"\nDry run: {changes} comment(s) would change. Run again with --apply to write them.")
    conn.close()


if __name__ == "__main__":
    main()
