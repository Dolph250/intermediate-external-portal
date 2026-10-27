#!/usr/bin/env python3
"""
sync_catalogue_to_postgres.py - copy what you catalogued in Collate back into PostgreSQL.

Collate keeps what you catalogue in its own store; ingest_gisdb.py copies Postgres -> Collate,
but nothing goes the other way. This brings the catalogue into the database:

  1. descriptions as COMMENTs on tables and columns (pgAdmin, QGIS, DBeaver, psql \\d+
     and the next ingestion all show them);
  2. everything else in two tables of a separate schema "catalogue":
       catalogue.datasets  - display name, description, theme, tier, tags, owners,
                             glossary terms, Collate link, last change, last sync
       catalogue.columns   - per column: data type, description, tags, glossary terms
     so SQL, QGIS and your own apps can read the catalogue next to the data:
       SELECT table_name, display_name, owners, tags FROM catalogue.datasets;

    python sync_catalogue_to_postgres.py                 # dry run: shows what would change
    python sync_catalogue_to_postgres.py --apply         # writes the comments
    python sync_catalogue_to_postgres.py --tables power_lv_rw towers_rw --apply
    python sync_catalogue_to_postgres.py --apply --comments-only     # skip the catalogue tables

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
        params = {"databaseSchema": schema, "limit": 100, "fields": "columns,tags,owners"}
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


CATALOGUE_DDL = """
CREATE SCHEMA IF NOT EXISTS catalogue;
CREATE TABLE IF NOT EXISTS catalogue.datasets (
    table_schema   TEXT NOT NULL,
    table_name     TEXT NOT NULL,
    fqn            TEXT NOT NULL,
    display_name   TEXT,
    description    TEXT,
    theme          TEXT,
    tier           TEXT,
    tags           TEXT[] NOT NULL DEFAULT '{}',
    glossary_terms TEXT[] NOT NULL DEFAULT '{}',
    owners         TEXT[] NOT NULL DEFAULT '{}',
    collate_url    TEXT,
    collate_version TEXT,
    collate_updated_at TIMESTAMPTZ,
    synced_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (table_schema, table_name)
);
CREATE TABLE IF NOT EXISTS catalogue.columns (
    table_schema   TEXT NOT NULL,
    table_name     TEXT NOT NULL,
    column_name    TEXT NOT NULL,
    ordinal        INTEGER,
    data_type      TEXT,
    description    TEXT,
    tags           TEXT[] NOT NULL DEFAULT '{}',
    glossary_terms TEXT[] NOT NULL DEFAULT '{}',
    synced_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (table_schema, table_name, column_name)
);
COMMENT ON SCHEMA catalogue IS 'Copied from the Collate catalogue by sync_catalogue_to_postgres.py - edit in Collate, not here.';
"""


def _split_tags(tag_list):
    tags = [t["tagFQN"] for t in tag_list or [] if t.get("source") != "Glossary"]
    terms = [t["tagFQN"] for t in tag_list or [] if t.get("source") == "Glossary"]
    return tags, terms


def write_catalogue_tables(cur, tables, pg_schema, host):
    """Upsert catalogue.datasets / catalogue.columns; returns how many rows changed."""
    import datetime
    cur.execute(CATALOGUE_DDL)
    changed = 0
    for t in tables:
        tags, terms = _split_tags(t.get("tags"))
        theme = next((x.split(".", 1)[1] for x in tags if x.startswith("Theme.")), None)
        tier = next((x.split(".", 1)[1] for x in tags if x.startswith("Tier.")), None)
        owners = [o.get("displayName") or o.get("name") for o in t.get("owners") or []]
        updated = (datetime.datetime.fromtimestamp(t["updatedAt"] / 1000, datetime.timezone.utc)
                   if t.get("updatedAt") else None)
        cur.execute("""
            INSERT INTO catalogue.datasets AS d (table_schema, table_name, fqn, display_name, description, theme,
                   tier, tags, glossary_terms, owners, collate_url, collate_version, collate_updated_at, synced_at)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s, now())
            ON CONFLICT (table_schema, table_name) DO UPDATE SET
                fqn = EXCLUDED.fqn, display_name = EXCLUDED.display_name, description = EXCLUDED.description,
                theme = EXCLUDED.theme, tier = EXCLUDED.tier, tags = EXCLUDED.tags,
                glossary_terms = EXCLUDED.glossary_terms, owners = EXCLUDED.owners,
                collate_url = EXCLUDED.collate_url, collate_version = EXCLUDED.collate_version,
                collate_updated_at = EXCLUDED.collate_updated_at, synced_at = now()
            WHERE (d.display_name, d.description, d.theme, d.tier, d.tags, d.glossary_terms, d.owners, d.collate_version)
                  IS DISTINCT FROM
                  (EXCLUDED.display_name, EXCLUDED.description, EXCLUDED.theme, EXCLUDED.tier, EXCLUDED.tags,
                   EXCLUDED.glossary_terms, EXCLUDED.owners, EXCLUDED.collate_version)
        """, (pg_schema, t["name"], t["fullyQualifiedName"], t.get("displayName"), plain(t.get("description")),
              theme, tier, tags, terms, owners, f"{host.rstrip('/')}/table/{t['fullyQualifiedName']}",
              str(t.get("version") or ""), updated))
        if cur.rowcount:
            print(f"  ~ catalogue.datasets: {t['name']}")
            changed += 1
        names = []
        for i, c in enumerate(t.get("columns") or [], 1):
            ctags, cterms = _split_tags(c.get("tags"))
            names.append(c["name"])
            cur.execute("""
                INSERT INTO catalogue.columns AS k (table_schema, table_name, column_name, ordinal, data_type,
                       description, tags, glossary_terms, synced_at)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s, now())
                ON CONFLICT (table_schema, table_name, column_name) DO UPDATE SET
                    ordinal = EXCLUDED.ordinal, data_type = EXCLUDED.data_type, description = EXCLUDED.description,
                    tags = EXCLUDED.tags, glossary_terms = EXCLUDED.glossary_terms, synced_at = now()
                WHERE (k.ordinal, k.data_type, k.description, k.tags, k.glossary_terms)
                      IS DISTINCT FROM (EXCLUDED.ordinal, EXCLUDED.data_type, EXCLUDED.description,
                                        EXCLUDED.tags, EXCLUDED.glossary_terms)
            """, (pg_schema, t["name"], c["name"], i, c.get("dataTypeDisplay") or c.get("dataType"),
                  plain(c.get("description")), ctags, cterms))
            changed += cur.rowcount
        # columns that no longer exist in the catalogue
        cur.execute("DELETE FROM catalogue.columns WHERE table_schema = %s AND table_name = %s "
                    "AND NOT (column_name = ANY(%s))", (pg_schema, t["name"], names))
        changed += cur.rowcount
    return changed


def main():
    load_env()
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--apply", action="store_true", help="write the comments (default: dry run)")
    ap.add_argument("--tables", nargs="*", help="only these tables")
    ap.add_argument("--comments-only", action="store_true", help="do not write the catalogue.* tables")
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
    present = []
    for t in tables:
        name = t["name"]
        cur.execute("SELECT to_regclass(%s)", (f'{pg_schema}."{name}"',))
        if cur.fetchone()[0] is None:
            print(f"  - {name}: not in this database, skipped")
            skipped += 1
            continue
        present.append(t)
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

    if not a.comments_only:
        changes += write_catalogue_tables(cur, present, pg_schema, host)

    if a.apply:
        conn.commit()
        print(f"\nWrote {changes} change(s) to {os.environ.get('PG_DB', 'gisdb')} "
              f"(comments on {pg_schema} tables" + ("" if a.comments_only else " + catalogue.datasets / catalogue.columns")
              + f"; {skipped} table(s) not in this database).")
    else:
        conn.rollback()
        print(f"\nDry run: {changes} change(s) would be written. Run again with --apply to write them.")
    conn.close()


if __name__ == "__main__":
    main()
