#!/bin/sh
# Web container entrypoint: ensures the target database exists, then
# runs migrations and starts gunicorn. Works on any fresh or existing
# volume — no manual `createdb` needed.

set -e

# Wait for Postgres, create the DB if needed, migrate, then serve.
# All database operations use Python (psycopg) so we don't need psql installed.
python -c "
import os, time
import psycopg

db_name = os.environ.get('POSTGRES_DB', 'practice')
db_host = os.environ.get('POSTGRES_HOST', 'db')
db_port = os.environ.get('POSTGRES_PORT', '5432')
db_user = os.environ.get('POSTGRES_USER', 'practice')
db_pass = os.environ.get('POSTGRES_PASSWORD', 'practice_dev_password')

# Wait for Postgres to accept connections (up to 60s)
print(f'Waiting for Postgres at {db_host}:{db_port}...', flush=True)
for _ in range(60):
    try:
        conn = psycopg.connect(
            host=db_host, port=db_port, user=db_user, password=db_pass,
            dbname='postgres', connect_timeout=2
        )
        conn.close()
        break
    except Exception:
        time.sleep(1)
else:
    print('ERROR: Postgres did not become ready in 60s', flush=True)
    exit(1)
print('Postgres is ready.', flush=True)

# Create the target database if it doesn't exist
conn = psycopg.connect(
    host=db_host, port=db_port, user=db_user, password=db_pass,
    dbname='postgres'
)
conn.autocommit = True
cur = conn.cursor()
cur.execute(\"SELECT 1 FROM pg_database WHERE datname = %s\", (db_name,))
if not cur.fetchone():
    print(f'Creating database {db_name}...', flush=True)
    cur.execute(f'CREATE DATABASE \"{db_name}\"')
else:
    print(f'Database {db_name} already exists.', flush=True)
conn.close()
"

echo "Running migrations..."
python manage.py migrate --noinput

echo "Starting gunicorn..."
exec gunicorn config.wsgi:application --bind 0.0.0.0:8000 --workers 2
