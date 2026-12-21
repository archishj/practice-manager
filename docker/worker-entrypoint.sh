#!/bin/sh
# Worker container entrypoint: waits for Postgres, then runs the django-q2
# cluster (processes async Google pushes + scheduled jobs).

set -e

python -c "
import os, time
import psycopg

for _ in range(60):
    try:
        psycopg.connect(
            host=os.environ.get('POSTGRES_HOST', 'db'),
            port=os.environ.get('POSTGRES_PORT', '5432'),
            user=os.environ.get('POSTGRES_USER', 'practice'),
            password=os.environ.get('POSTGRES_PASSWORD', ''),
            dbname=os.environ.get('POSTGRES_DB', 'practice'),
            connect_timeout=2,
        ).close()
        break
    except Exception:
        time.sleep(1)
else:
    print('ERROR: Postgres did not become ready in 60s', flush=True)
    exit(1)
"

echo "Postgres ready — starting qcluster..."
exec python manage.py qcluster
