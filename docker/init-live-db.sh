#!/bin/bash
# Auto-created by the postgres image on FIRST startup only.
# Creates the live database alongside the dev database so both exist
# from the very first `docker compose up`.
set -e
psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" <<-EOSQL
    SELECT 'CREATE DATABASE practice_live'
    WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'practice_live')\gexec
EOSQL
