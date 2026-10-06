-- Run once in pgAdmin (Query Tool on the "postgres" database) or psql, as postgres.
-- Creates the public portal database and a login role that owns it.
-- Change the password before running.

CREATE ROLE rsa_portal LOGIN PASSWORD 'Change-Me-2026!';
CREATE DATABASE rsa_public_portal OWNER rsa_portal ENCODING 'UTF8';

-- Then connect to rsa_public_portal and run schema.sql (or: python public_api.py init-db).
