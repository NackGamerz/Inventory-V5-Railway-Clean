# Catatan kerja transparan — V5.0 milestone 1

## Berkas yang dibuat
- `compose.yaml`: dua container, web FastAPI dan database PostgreSQL 16.
- `sql/001_schema.sql`: tabel users, sessions, items, categories, suppliers, teams, movements, wishlists, audit_logs.
- `app/main.py`: API transaksi atomik, auth, wishlist, import Excel, referensi, audit dan ringkasan.
- `app/core.py`: konversi satuan dan hash password.
- `app/static/index.html`: UI lokal dasar.
- `tests/test_core.py`: pemeriksaan aturan konversi dan password.

## Proteksi data
- Semua transaksi mengunci baris stok via `SELECT ... FOR UPDATE`, lalu menulis movement dan stok dalam satu transaksi PostgreSQL.
- `request_key` unik mencegah request yang sama menggandakan stok; request paralel dengan item sama dicek ulang setelah lock.
- Wishlist menambah stok hanya ketika konfirmasi penerimaan; penerimaan sebagian tidak boleh melampaui target.
- Jika batalkan barang masuk membuat stok negatif, server menolak pembatalan.
- Stok barang lama tidak dikonversi diam-diam; perubahan rasio ditolak saat stok/riwayat ada.
- Password developer awal diatur melalui `.env` (minimal 10 karakter) dan disimpan dengan PBKDF2.

## Status pengujian
- Unit test `tests/test_core.py` bisa dijalankan tanpa database.
- Kode Python dipastikan bisa dikompilasi (`py_compile`).
- Pemeriksaan statis HTML/JavaScript dilaporkan dalam hasil tes.
- **Integration test dengan Docker/PostgreSQL nyata di Windows belum dieksekusi** dari lingkungan ini bila Docker engine tidak tersedia.
- Masih ada modul yang belum setara V4.6.4, lihat `MIGRATION_MAP.md`.

## Keterbatasan arsitektur saat ini
- Login belum mempunyai rate limiting per IP; hanya untuk komputer lokal.
- Admin UI pengguna, ekspor PDF/Excel lengkap, edit/hapus referensi, migrasi data produksi, laporan lanjutan belum selesai.
- Import Excel menggunakan dua tahapan preview/commit; server tetap memvalidasi setiap baris saat commit.
- Belum ada UI migrasi konversi untuk stok lama, sehingga pembaruan rasio terproteksi.
- Password root database di `.env` adalah rahasia lokal, jangan diunggah ke repo.
