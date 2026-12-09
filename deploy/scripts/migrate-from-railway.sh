#!/usr/bin/env bash
# Memindahkan database inventaris dari Railway ke PostgreSQL di VPS.
# Boleh dijalankan berulang (gladi maupun pindah resmi):
# isi database inventaris di VPS akan DITIMPA dengan data terbaru dari Railway.
#
# Pemakaian (dari folder deploy/):
#   ./scripts/migrate-from-railway.sh
#   -> skrip meminta DATABASE_PUBLIC_URL Railway (input tersembunyi)
set -euo pipefail

cd "$(dirname "$0")/.."
COMPOSE=(docker compose -f compose.prod.yaml)
APP_DB="inventaris"
APP_ROLE="inventaris_app"

if [[ ! -f .env || ! -f app.env ]]; then
  echo "File deploy/.env atau deploy/app.env belum ada. Salin dari file .example lalu isi." >&2
  exit 1
fi

PG_MAJOR=$(grep -E '^PG_MAJOR=' .env | tail -n1 | cut -d= -f2 | tr -d '[:space:]' || true)
PG_MAJOR=${PG_MAJOR:-17}
PG_IMAGE="postgres:${PG_MAJOR}"

SRC_URL="${1:-}"
if [[ -z "$SRC_URL" ]]; then
  read -rsp "Tempel DATABASE_PUBLIC_URL dari Railway lalu tekan Enter: " SRC_URL
  echo
fi
if [[ "$SRC_URL" != postgres://* && "$SRC_URL" != postgresql://* ]]; then
  echo "URL tidak valid: harus diawali postgres:// atau postgresql://" >&2
  exit 1
fi

TS=$(date +%Y%m%d-%H%M%S)
mkdir -p migration
DUMP_NAME="railway-${TS}.dump"
DUMP="migration/${DUMP_NAME}"
LOG="migration/restore-${TS}.log"

read -r -d '' COUNT_SQL <<'SQL' || true
SELECT table_name,
       (xpath('/row/c/text()',
              query_to_xml(format('SELECT count(*) AS c FROM %I.%I', table_schema, table_name),
                           false, true, '')))[1]::text AS row_count
FROM information_schema.tables
WHERE table_schema = 'public' AND table_type = 'BASE TABLE'
ORDER BY table_name;
SQL

APP_WAS_RUNNING=0
restart_app() {
  if (( APP_WAS_RUNNING )); then
    "${COMPOSE[@]}" start app >/dev/null || true
    APP_WAS_RUNNING=0
  fi
}
trap restart_app EXIT

echo "1/6  Memeriksa versi PostgreSQL di Railway..."
SRC_VER_NUM=$(docker run --rm "$PG_IMAGE" psql "$SRC_URL" -Atc "SHOW server_version_num")
SRC_MAJOR=$(( SRC_VER_NUM / 10000 ))
echo "     Railway: PostgreSQL ${SRC_MAJOR}  |  VPS: PostgreSQL ${PG_MAJOR}"
if (( SRC_MAJOR > PG_MAJOR )); then
  echo "Versi Railway lebih baru dari VPS. Ubah PG_MAJOR di deploy/.env menjadi ${SRC_MAJOR}" >&2
  echo "SEBELUM database VPS dibuat (lihat README bagian Troubleshooting)." >&2
  exit 1
fi

echo "2/6  Mengambil dump dari Railway..."
docker run --rm --user "$(id -u):$(id -g)" -v "$PWD/migration:/out" "$PG_IMAGE" \
  pg_dump "$SRC_URL" --format=custom --no-owner --no-acl -f "/out/${DUMP_NAME}"
echo "     Tersimpan: ${DUMP} ($(du -h "$DUMP" | cut -f1))"

echo "3/6  Menyalakan database VPS..."
"${COMPOSE[@]}" up -d db
for i in $(seq 1 60); do
  if "${COMPOSE[@]}" exec -T db pg_isready -h 127.0.0.1 -U postgres -d postgres >/dev/null 2>&1 \
     && [[ "$("${COMPOSE[@]}" exec -T db psql -U postgres -d postgres -Atc \
           "SELECT 1 FROM pg_roles WHERE rolname = '${APP_ROLE}'" 2>/dev/null)" == "1" ]]; then
    break
  fi
  if (( i == 60 )); then
    echo "Database VPS tidak kunjung siap. Cek: docker compose -f compose.prod.yaml logs db" >&2
    exit 1
  fi
  sleep 2
done
echo "     Database VPS siap."

echo "4/6  Menghentikan aplikasi sementara (jika sedang berjalan)..."
if "${COMPOSE[@]}" ps --status running --services 2>/dev/null | grep -qx app; then
  APP_WAS_RUNNING=1
  "${COMPOSE[@]}" stop app >/dev/null
  echo "     Aplikasi dihentikan sementara."
else
  echo "     Aplikasi belum berjalan, lanjut."
fi

echo "5/6  Memulihkan data ke database '${APP_DB}' (isi lama ditimpa)..."
"${COMPOSE[@]}" cp "$DUMP" db:/tmp/restore.dump
set +e
"${COMPOSE[@]}" exec -T db pg_restore -U "$APP_ROLE" -d "$APP_DB" \
  --clean --if-exists --no-owner --no-acl /tmp/restore.dump 2> "$LOG"
RESTORE_STATUS=$?
set -e
"${COMPOSE[@]}" exec -T db rm -f /tmp/restore.dump
if (( RESTORE_STATUS == 0 )); then
  echo "     Restore selesai tanpa error."
else
  echo "     PERINGATAN: pg_restore melaporkan error. Detail lengkap: ${LOG}" >&2
  grep -i -m 10 "error" "$LOG" >&2 || true
fi

echo "6/6  Membandingkan jumlah baris tiap tabel..."
RAILWAY_COUNTS="migration/counts-railway-${TS}.txt"
VPS_COUNTS="migration/counts-vps-${TS}.txt"
docker run --rm "$PG_IMAGE" psql "$SRC_URL" -At -F ' ' -c "$COUNT_SQL" > "$RAILWAY_COUNTS"
"${COMPOSE[@]}" exec -T db psql -U "$APP_ROLE" -d "$APP_DB" -At -F ' ' -c "$COUNT_SQL" > "$VPS_COUNTS"
if diff -u "$RAILWAY_COUNTS" "$VPS_COUNTS"; then
  echo "     COCOK: $(wc -l < "$VPS_COUNTS") tabel, jumlah baris sama persis dengan Railway."
else
  echo "     PERHATIAN: ada perbedaan jumlah baris (lihat di atas)." >&2
  echo "     Wajar jika aplikasi di Railway masih menerima data baru selama migrasi." >&2
fi

restart_app
echo "Selesai. Dump tersimpan di ${DUMP}"
