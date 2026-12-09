# Migrasi Sistem Inventaris: Railway → VPS Hostinger

Folder `deploy/` ini berisi semua yang dibutuhkan untuk menjalankan sistem inventaris
(FastAPI + PostgreSQL) di VPS Hostinger, lengkap dengan HTTPS otomatis, user database
terpisah, pemindahan data dari Railway, dan backup harian.

## Isi folder

| File | Fungsi |
|---|---|
| `compose.prod.yaml` | Menjalankan 3 container: `app` (FastAPI), `db` (PostgreSQL), `caddy` (HTTPS) |
| `Caddyfile` | Mengarahkan domain ke aplikasi dan mengurus sertifikat HTTPS |
| `.env.example` | Template domain, versi PostgreSQL, dan password database |
| `app.env.example` | Template variabel milik aplikasi (disalin dari Railway) |
| `db-init/01-init-inventaris.sh` | Membuat user `inventaris_app` dan database `inventaris` saat start pertama |
| `scripts/migrate-from-railway.sh` | Memindahkan data dari Railway lalu membandingkan jumlah baris tiap tabel |
| `scripts/backup.sh` | Backup harian dengan rotasi 14 hari |
| `.gitignore` | Mencegah file berisi password, dump, dan backup ikut ter-commit |

## Arsitektur

```
Internet ──► Caddy (port 80/443, HTTPS) ──► app (FastAPI) ──► db (PostgreSQL)
                    jaringan "web"            "web" + "db_net"    hanya "db_net" (internal)
```

PostgreSQL berada di jaringan `db_net` yang bersifat internal, jadi tidak bisa dijangkau
dari internet. Aplikasi masuk ke database memakai user `inventaris_app`, yang hanya
punya akses ke database `inventaris`.

---

## Tahap 0 — Cek asumsi di repo (di laptop, 5 menit)

Paket ini disusun berdasarkan struktur repo yang terlihat: `app/Dockerfile`,
`app/main.py` (FastAPI), dan `app/requirements.txt`. Jalankan perintah berikut
di terminal VS Code (folder utama repo):

```bash
grep -nE "CMD|EXPOSE|ENTRYPOINT|uvicorn|gunicorn" app/Dockerfile
grep -nA3 "build" compose.yaml
grep -rnE "DATABASE_URL|getenv|environ" app/*.py | head -20
grep -rnE "sslmode|ssl" app/*.py | head -20
```

| Yang dicek | Harapan | Kalau berbeda |
|---|---|---|
| Bagian `build` di `compose.yaml` lama | `context: ./app` (atau `build: ./app`) | Jika `context: .` dengan `dockerfile: app/Dockerfile`, ubah bagian `app` → `build` di `compose.prod.yaml` menjadi `context: ..` dan `dockerfile: app/Dockerfile` |
| Port di `CMD`/`EXPOSE` | `8000`, atau membaca `$PORT` | Isi `APP_PORT` di `deploy/.env` dengan port yang benar |
| Host uvicorn | `--host 0.0.0.0` | Ubah di Dockerfile; `127.0.0.1` tidak bisa diakses dari Caddy |
| Nama variabel database | `DATABASE_URL` | Ganti nama variabel di `compose.prod.yaml` (bagian `app` → `environment`) |
| Pengaturan SSL database | Tidak dipaksa `sslmode=require` | Jadikan kondisional; PostgreSQL lokal di Docker tidak memakai SSL |

Lalu **salin folder `deploy/` ini ke folder utama repo**, commit, dan push dari VS Code.

---

## Tahap 1 — Siapkan VPS Hostinger

1. Beli VPS **KVM 1** atau **KVM 2**, pilih template **Ubuntu 24.04 with Docker**.
   Catat alamat IP VPS dan password root.
2. Login dari terminal laptop:
   ```bash
   ssh root@IP_VPS
   ```
3. Buat user khusus agar tidak bekerja sebagai root:
   ```bash
   adduser deploy
   usermod -aG sudo,docker deploy
   ```
4. Buka hanya port yang dibutuhkan, di hPanel → VPS → **Firewall** (atau dengan `ufw`):
   ```bash
   ufw allow OpenSSH
   ufw allow 80/tcp
   ufw allow 443/tcp
   ufw enable
   ```
5. Keluar, lalu login ulang sebagai user baru: `ssh deploy@IP_VPS`

## Tahap 2 — Ambil kode dari GitHub

1. Buat deploy key (kunci khusus VPS, hanya bisa membaca repo):
   ```bash
   ssh-keygen -t ed25519 -C "vps-inventaris" -f ~/.ssh/github_inventaris -N ""
   cat ~/.ssh/github_inventaris.pub
   ```
2. Salin hasil `cat` ke GitHub → repo → **Settings → Deploy keys → Add deploy key**
   (biarkan *Allow write access* tidak dicentang).
3. Daftarkan kunci itu untuk GitHub:
   ```bash
   printf 'Host github.com\n  IdentityFile ~/.ssh/github_inventaris\n  IdentitiesOnly yes\n' >> ~/.ssh/config
   chmod 600 ~/.ssh/config
   ```
4. Clone repo dan pindah ke branch yang dipakai Railway (cek di Railway → service
   aplikasi → Settings → Source):
   ```bash
   git clone git@github.com:NAMA_AKUN/NAMA_REPO.git ~/inventaris
   cd ~/inventaris
   git checkout NAMA_BRANCH
   ```

## Tahap 3 — Isi konfigurasi

```bash
cd ~/inventaris/deploy
cp .env.example .env
cp app.env.example app.env
chmod +x scripts/*.sh db-init/*.sh
openssl rand -hex 24      # jalankan 2x: untuk POSTGRES_PASSWORD dan INVENTARIS_DB_PASSWORD
nano .env
nano app.env
```

- **`.env`**: isi `APP_DOMAIN`, `APP_PORT`, dan dua password.
- **`app.env`**: salin variabel dari Railway → service aplikasi → **Variables**,
  **kecuali** `DATABASE_URL`, `PORT`, dan semua `RAILWAY_*`.

**Penting — tentukan `PG_MAJOR` sekarang**, sebelum database VPS dijalankan pertama kali.
Cek versi PostgreSQL di Railway (lihat Tahap 5 langkah 1 untuk mendapatkan URL-nya):

```bash
docker run --rm postgres:17 psql "DATABASE_PUBLIC_URL_RAILWAY" -Atc "SHOW server_version"
```

`PG_MAJOR` di `.env` harus **sama atau lebih besar** dari angka depan hasil perintah itu.

## Tahap 4 — Arahkan subdomain ke VPS

Di hPanel → **Domain → DNS / Nameserver**, tambahkan record:

| Tipe | Nama | Isi | TTL |
|---|---|---|---|
| A | `inventaris` | IP VPS | 300 |

Tunggu beberapa menit, lalu cek dari laptop: `nslookup inventaris.domainanda.com`
harus menampilkan IP VPS. Caddy baru bisa membuat sertifikat HTTPS setelah langkah ini berhasil.

## Tahap 5 — Gladi pemindahan data

1. Di Railway → service **Postgres** → Settings → Networking, aktifkan **TCP Proxy**.
   Lalu salin nilai variabel **`DATABASE_PUBLIC_URL`** dari tab Variables.
2. Jalankan skrip migrasi di VPS:
   ```bash
   cd ~/inventaris/deploy
   ./scripts/migrate-from-railway.sh
   ```
   Tempel URL saat diminta (input tidak ditampilkan di layar).

Skrip ini menjalankan 6 langkah: memeriksa versi, mengambil dump, menyalakan database VPS,
menghentikan aplikasi sementara (jika berjalan), me-restore data, lalu **membandingkan jumlah
baris setiap tabel** antara Railway dan VPS. Hasil yang diharapkan:

```
COCOK: N tabel, jumlah baris sama persis dengan Railway.
```

## Tahap 6 — Jalankan aplikasi dan uji

```bash
docker compose -f compose.prod.yaml up -d --build
docker compose -f compose.prod.yaml ps
docker compose -f compose.prod.yaml logs -f app      # Ctrl+C untuk keluar
```

Buka `https://inventaris.domainanda.com` dan uji fungsi-fungsi utama: login, daftar
barang, transaksi masuk/keluar, laporan, export CSV, dan import Excel.

Selama tahap uji, aplikasi di Railway tetap berjalan seperti biasa.

## Tahap 7 — Pindah resmi (cutover)

1. Umumkan jeda singkat ke pengguna (sekitar 15 menit).
2. Di Railway, hentikan **service aplikasi** supaya tidak ada data baru yang masuk.
   Service **Postgres** di Railway tetap dibiarkan hidup.
3. Jalankan ulang skrip migrasi untuk mengambil data terakhir:
   ```bash
   ./scripts/migrate-from-railway.sh
   ```
   Kali ini hasil perbandingan harus **COCOK**.
4. Pastikan aplikasi berjalan: `docker compose -f compose.prod.yaml ps`
5. Bagikan alamat baru ke pengguna.

## Tahap 8 — Backup otomatis

1. Uji sekali secara manual:
   ```bash
   ./scripts/backup.sh
   ls -lh backups/
   ```
2. Pasang jadwal harian (`crontab -e`, lalu tambahkan baris ini):
   ```
   30 2 * * * /home/deploy/inventaris/deploy/scripts/backup.sh >> /home/deploy/backup-inventaris.log 2>&1
   ```
3. Simpan salinan di luar VPS secara berkala, misalnya setiap minggu dari laptop:
   ```bash
   scp deploy@IP_VPS:~/inventaris/deploy/backups/*.dump ./backup-inventaris/
   ```

Backup mingguan bawaan Hostinger tetap aktif sebagai lapisan kedua.

## Tahap 9 — Bersihkan Railway (setelah ±7 hari stabil)

1. Matikan **TCP Proxy** di service Postgres Railway.
2. Simpan satu dump terakhir dari folder `deploy/migration/` sebagai arsip.
3. Hapus service di Railway dan hentikan langganannya.

---

## Update aplikasi ke depan

Setelah ada perubahan kode yang sudah di-push ke GitHub:

```bash
cd ~/inventaris
git pull
cd deploy
docker compose -f compose.prod.yaml up -d --build app
```

## Memulihkan dari backup

```bash
cd ~/inventaris/deploy
docker compose -f compose.prod.yaml stop app
docker compose -f compose.prod.yaml cp backups/NAMA_FILE.dump db:/tmp/restore.dump
docker compose -f compose.prod.yaml exec -T db pg_restore -U inventaris_app -d inventaris \
  --clean --if-exists --no-owner --no-acl /tmp/restore.dump
docker compose -f compose.prod.yaml start app
```

## Troubleshooting

| Gejala | Penyebab yang mungkin | Solusi |
|---|---|---|
| Situs tidak terbuka / sertifikat gagal | DNS belum mengarah ke VPS, atau port 80/443 tertutup | Cek `nslookup`, firewall hPanel, dan `docker compose -f compose.prod.yaml logs caddy` |
| `502 Bad Gateway` | `APP_PORT` salah, uvicorn listen di `127.0.0.1`, atau aplikasi crash | `docker compose -f compose.prod.yaml logs app`; cocokkan port dengan Dockerfile |
| `server does not support SSL` di log aplikasi | Kode memaksa SSL ke database | Jadikan SSL kondisional (lihat Tahap 0) |
| Skrip berhenti: "Versi Railway lebih baru" | `PG_MAJOR` lebih kecil dari versi Railway | Lihat baris berikutnya |
| Perlu mengganti `PG_MAJOR` setelah database dibuat | Data PostgreSQL terkunci ke versi mayornya | Jika belum ada data penting: `docker compose -f compose.prod.yaml down`, `docker volume rm platform_pgdata`, ubah `PG_MAJOR`, ulangi Tahap 5. Untuk versi 18 ke atas, ubah juga target volume di `compose.prod.yaml` menjadi `/var/lib/postgresql` |
| `pg_restore` error tentang `extension` | Ekstensi tertentu butuh hak admin | `docker compose -f compose.prod.yaml exec db psql -U postgres -d inventaris -c "CREATE EXTENSION IF NOT EXISTS nama_ekstensi;"`, lalu jalankan ulang skrip migrasi |
| Jumlah baris berbeda saat gladi | Railway masih menerima data baru | Normal saat gladi; saat cutover pastikan aplikasi Railway sudah dihentikan |
