# Databases

Two different databases are involved; keep them separate.

| Database | What's in it | Where |
|---|---|---|
| `gisdb` | the geospatial tables (power, towers, buildings…) | Docker PostGIS (port 5434) today; optionally your PostgreSQL 18 |
| `rsa_public_portal` | public visitor accounts, views, shares | your PostgreSQL 18 locally; cPanel PostgreSQL on the server |

Passwords are never stored: `public_users.password_hash` holds an **scrypt** hash
(random salt, memory-hard). Nobody, including admins, can read a password back;
a forgotten password can only be replaced.

---------------------------------------------------------------------

## 1. Public portal database on your PC (PostgreSQL 18, pgAdmin)

1. pgAdmin › PostgreSQL 18 › Databases › `postgres` › right-click › **Query Tool**.
2. Open `db/create_public_db.sql`, change the password, run it (F5).
3. Refresh Databases › `rsa_public_portal` › Query Tool › open `db/schema.sql` › run.
   (Or, with the API files in place: `python public_api.py init-db`.)
4. Check: `SELECT * FROM public_users;` returns an empty table with columns
   id, first_name, last_name, email, phone, organisation, password_hash, status, …

## 2. On the server (cPanel PostgreSQL)

1. cPanel › **PostgreSQL Databases**:
   - Create database `rsaportal` (cPanel names it `wheercwd_rsaportal`).
   - Create user `rsaportal` with a strong password (`wheercwd_rsaportal`).
   - Add the user to the database, **ALL PRIVILEGES**.
2. Add to `~/.geohub.env`:
   ```
   PUBLIC_DB_URL=dbname=wheercwd_rsaportal user=wheercwd_rsaportal password=THE_PASSWORD host=localhost
   PUBLIC_SCHEMAS=rsa_gisdb.gisdb.public,ArcGISOnline.ArcGIS_Online_DISA_Database.FeatureLayers
   PUBLIC_EXCLUDE_TAGS=PII.Sensitive
   PUBLIC_PORTAL_ORIGINS=https://dolph250.github.io,http://localhost:5180
   ```
3. Upload `public_api.py`, `schema.sql` and the updated `access_api.py` to the folder the
   server loads access_api from (the website folder `~/parking.wheelsgaming.com/` - check
   with the `find_spec` command from earlier), and the updated `passenger_wsgi.py`.
   If you prefer to edit passenger_wsgi.py by hand, it is two lines:
   ```python
   _pub, _pub_err = _load("public_api")                         # after the _map line
   "/geohub/public": _bridge(_pub, _pub_err, "public portal"),  # in the mounts dict
   ```
4. cPanel Terminal. Do **not** `source` the env file: values with spaces (like
   PUBLIC_DB_URL) break in bash. public_api.py reads `~/.geohub.env` by itself.
   ```bash
   sed -i 's/\r$//' ~/.geohub.env        # remove Windows line endings (once)
   source ~/virtualenv/parking.wheelsgaming.com/3.10/bin/activate
   cd ~/parking.wheelsgaming.com
   python public_api.py init-db            # -> Tables ready: public_users, dataset_views, dataset_shares
   pkill -f lswsgi; touch ~/parking.wheelsgaming.com/tmp/restart.txt
   curl -s https://parking.wheelsgaming.com/geohub/public/stats
   ```
   Expect `{"datasets":95,…}`. (The API also creates missing tables by itself on first use.)

## 3. Importing gisdb_2024_3_6.sql into PostgreSQL 18 (optional)

Your tables already live in the Docker PostGIS on port 5434 (that is what Collate catalogued).
Import into PostgreSQL 18 only if you want a native copy, e.g. to stop using Docker.

1. **PostGIS for PostgreSQL 18**: Start menu › *Application Stack Builder* › PostgreSQL 18 ›
   Spatial Extensions › **PostGIS 3.x for PG18** › install (accept the defaults).
2. Is the file plain SQL or a pgAdmin "custom" backup? In PowerShell:
   ```powershell
   Get-Content D:\dbinfra\gisdb_2024_3_6.sql -TotalCount 3
   ```
   Text like `-- PostgreSQL database dump` = plain SQL. `PGDMP` = custom format.
3. Create the database (pgAdmin Query Tool on `postgres`):
   ```sql
   CREATE DATABASE gisdb_local;
   ```
   then on `gisdb_local`:
   ```sql
   CREATE EXTENSION postgis;
   ```
4. Import (Command Prompt; takes a while for 2.6 GB):
   ```bat
   set PATH=C:\Program Files\PostgreSQL\18\bin;%PATH%
   REM plain SQL:
   psql -U postgres -d gisdb_local -v ON_ERROR_STOP=0 -f D:\dbinfra\gisdb_2024_3_6.sql > D:\dbinfra\import_log.txt 2>&1
   REM custom format (PGDMP):
   pg_restore -U postgres -d gisdb_local --no-owner -j 4 D:\dbinfra\gisdb_2024_3_6.sql
   ```
   Errors like `role "xyz" does not exist` or `extension "postgis" already exists` are harmless.
5. Check: `SELECT count(*) FROM public.power_lv_rw;` and in pgAdmin the tables appear under
   gisdb_local › Schemas › public › Tables.
6. To use it instead of Docker, change `PG_PORT=5432` and `PG_DB=gisdb_local` in
   `D:\dbinfra\collate\.env`, and re-create the read-only roles (`profiler_ro`, `chatbot_ro`) there.

## 4. Bringing the catalogue into PostgreSQL

Cataloguing in Collate (descriptions, display names, tags, owners, glossary terms) does
**not** change PostgreSQL by itself: `ingest_gisdb.py` copies Postgres -> Collate, and
`sync_catalogue_to_postgres.py` copies Collate -> Postgres. It writes:

| Where | What |
|---|---|
| `COMMENT ON TABLE / COLUMN` | descriptions - shown by pgAdmin, QGIS, DBeaver, `\d+` |
| `catalogue.datasets` | display name, description, theme, tier, tags, glossary terms, owners, Collate link, last change |
| `catalogue.columns` | each column's type, description, tags, glossary terms |

**Run it** (the database Collate catalogued is the Docker PostGIS on port 5434):
```bat
cd D:\dbinfra\collate
copy D:\dbinfra\rsa_public_portal\db\sync_catalogue_to_postgres.py .
set PG_USER=postgres
set PG_PASSWORD=<the Docker postgres password>
python sync_catalogue_to_postgres.py            REM dry run: lists what would change
python sync_catalogue_to_postgres.py --apply    REM writes comments + catalogue.* tables
```
Use `postgres` (it owns the tables); the read-only roles (`profiler_ro`, `chatbot_ro`) cannot write
comments. Running it again only changes what changed in Collate since the last run.

**Check in pgAdmin** (gisdb › Query Tool):
```sql
SELECT table_name, display_name, theme, owners, tags FROM catalogue.datasets ORDER BY 1;
SELECT column_name, data_type, description FROM catalogue.columns WHERE table_name = 'power_lv_rw';
```
Let the read-only roles see it too:
```sql
GRANT USAGE ON SCHEMA catalogue TO profiler_ro, chatbot_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA catalogue TO profiler_ro, chatbot_ro;
```

**Keep it in step automatically** (every night at 02:00):
```bat
schtasks /Create /SC DAILY /ST 02:00 /TN "GeoHub catalogue sync" ^
  /TR "cmd /c cd /d D:\dbinfra\collate && set PG_USER=postgres&& set PG_PASSWORD=YOUR_PW&& python sync_catalogue_to_postgres.py --apply >> sync_log.txt 2>&1"
```
Edit in Collate (or the GeoHub portal), never in `catalogue.*`: the next sync overwrites it.
