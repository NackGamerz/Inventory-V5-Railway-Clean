# Inventory V5.0 — Windows Docker Local Development

## 1. Persiapan
- Install **Docker Desktop for Windows** dan aktifkan WSL2 bila diminta.
- Ekstrak paket ZIP ke folder misalnya `C:\Inventory-V5-DEV`.
- Buka File Explorer di folder itu, klik address bar, ketik `powershell`, Enter.
- Pastikan Docker Desktop sudah berjalan.

## 2. Atur password
Salin `.env.example` menjadi `.env` (perhatikan ekstensi), lalu **ganti** `DB_PASSWORD` dan `ADMIN_PASSWORD` dengan password acak yang kuat, masing-masing minimal 10 karakter. Jangan gunakan password Google.

Contoh PowerShell:
```powershell
Copy-Item .env.example .env
notepad .env
```
Password hanya disimpan dalam `.env` lokal. Jangan kirim `.env` ke orang lain atau GitHub. Password user disimpan sebagai PBKDF2-SHA256, bukan teks biasa.

## 3. Jalankan
```powershell
docker compose up -d --build
docker compose ps
```
Buka `http://localhost:8088`. Login dengan `ADMIN_USERNAME` dan `ADMIN_PASSWORD` yang diatur pada `.env`.
Cek health: `http://localhost:8088/api/health`.
Dokumentasi API: `http://localhost:8088/api/docs`.

## 4. Uji sistem (pakai DATA UJI)
1. Tambah Master `BRG001 / Sekrup`, satuan dasar `Pcs`, pack `Pack` isi 5, box `Box` isi 12 pack, satuan utama `Box`.
2. Barang Masuk 2 Box → seharusnya stok 120 Pcs.
3. Barang Keluar 2 Pack → seharusnya stok 110 Pcs.
4. Checklist Belanja: buat daftar untuk minggu saat ini; link ke Master; centang dan konfirmasi sebagian, lalu sisanya.
5. Pastikan riwayat dan stok berubah; jangan mencatat barang yang sama dua kali melalui metode terpisah.
6. Coba transaksi stok melebihi stok tersedia (harus ditolak).
7. Coba import Excel Master baru melalui menu Pengaturan.

## 5. Lihat log secara transparan
```powershell
docker compose logs -f web
docker compose logs -f db
```
Hentikan layanan tanpa menghapus data:
```powershell
docker compose down
```
Jalankan lagi dengan `docker compose up -d`.
**Jangan** jalankan `docker compose down -v` karena akan menghapus volume database.

## 6. Backup lokal (contoh)
```powershell
docker compose exec -T db pg_dump -U inventory -d inventory_dev > inventory_dev_backup.sql
```
Simpan hasil backup di lokasi lain. Uji pemulihan pada database uji terpisah sebelum mengandalkannya. PostgreSQL volume Docker **bukan backup**.

## Batasan dan keselamatan
- Hanya port `127.0.0.1:8088` yang dibuka pada komputer lokal. **Jangan expose ke internet**.
- **Tidak ada migrasi otomatis** dari Google Sheets. V4.5 Release sama sekali tidak disentuh.
- Tidak ada data produksi atau akun asli di paket ini.
- SQL init hanya dijalankan ketika volume database dibuat pertama kali.
- Paket untuk development dan demonstrasi. Belum diaudit keamanan, diuji beban, maupun diuji Docker di Windows user.
- File sumber, perubahan, dan pengujian dijelaskan di `docs/`.
