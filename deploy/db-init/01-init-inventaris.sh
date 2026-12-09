#!/bin/bash
# Dijalankan otomatis oleh image postgres HANYA saat volume data masih kosong
# (start pertama). Membuat user dan database khusus aplikasi inventaris.
set -euo pipefail

: "${INVENTARIS_DB_PASSWORD:?INVENTARIS_DB_PASSWORD belum diisi di deploy/.env}"

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
  -v app_password="$INVENTARIS_DB_PASSWORD" <<'EOSQL'
CREATE ROLE inventaris_app LOGIN PASSWORD :'app_password';
CREATE DATABASE inventaris OWNER inventaris_app;
REVOKE CONNECT ON DATABASE inventaris FROM PUBLIC;
REVOKE CONNECT ON DATABASE postgres FROM PUBLIC;
EOSQL

echo "db-init: user inventaris_app dan database inventaris siap."
