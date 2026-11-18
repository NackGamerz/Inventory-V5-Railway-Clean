"""Safe first-time bootstrap for a *new staging* PostgreSQL database only.
Do not repurpose this as an in-place migration tool for production.
"""
import os
from pathlib import Path
import psycopg

if os.getenv('STAGING_MODE') != '1':
    raise SystemExit('STAGING_MODE=1 required to initialize staging database')

connargs={
    'host':os.environ['DB_HOST'],
    'dbname':os.environ['DB_NAME'],
    'user':os.environ['DB_USER'],
    'password':os.environ['DB_PASSWORD'],
    'connect_timeout':10,
}
required=['users','sessions','categories','suppliers','teams','items','movements','wishlists','audit_logs']
with psycopg.connect(**connargs) as conn:
    with conn.cursor() as cur:
        # Advisory transaction lock prevents concurrent bootstrap deployments.
        cur.execute('SELECT pg_advisory_xact_lock(90261116)')
        cur.execute("SELECT tablename FROM pg_tables WHERE schemaname='public'")
        names={row[0] for row in cur.fetchall()}
        existing=set(required)&names
        if not existing:
            # Fail closed if database is not empty; no accidental bootstrap over other data.
            if names:
                raise RuntimeError('Database contains unrelated tables. Use a fresh empty staging database.')
            print('Creating initial Inventory staging schema...')
            cur.execute(Path(__file__).with_name('schema.sql').read_text(encoding='utf-8'))
        elif existing != set(required):
            raise RuntimeError('Partial Inventory schema detected. Refusing automatic migration.')
        else:
            print('Existing Inventory schema detected; leaving data untouched.')
        # Staging-specific security table; safe and idempotent.
        cur.execute("""CREATE TABLE IF NOT EXISTS login_limits (
            identifier TEXT PRIMARY KEY,
            attempts INTEGER NOT NULL DEFAULT 0,
            window_start TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )""")
    conn.commit()
print('Staging database schema ready.')
