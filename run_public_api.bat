@echo off
REM Starts the public portal API on http://localhost:8040 for local development.
REM Put this folder next to access_api.py and mailer.py (D:\dbinfra\geohub-portal).
cd /d %~dp0
set PUBLIC_DB_URL=dbname=rsa_public_portal user=rsa_portal password=Change-Me-2026! host=localhost port=5432
set OM_URL=https://wheelsgaming-com.free-1.getcollate.cloud/api/v1
REM set OM_TOKEN=<your Collate personal access token>
set PUBLIC_SCHEMAS=rsa_gisdb.gisdb.public,ArcGISOnline.ArcGIS_Online_DISA_Database.FeatureLayers
set ACCESS_PUBLIC_URL=https://parking.wheelsgaming.com/geohub/access
set PUBLIC_PORTAL_ORIGINS=http://localhost:5180
python -m uvicorn public_api:app --port 8040 --reload
