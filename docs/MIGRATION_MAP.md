# Peta migrasi dari V4.6.4 ke V5.0

Sumber referensi: `reference/V4.6.4_Code.gs`, `reference/V4.6.4_Index.html` (kode referensi tidak disertakan dalam paket akhir untuk menjaga paket ringkas). Tidak ada koneksi ke V4.5 Release.

| Modul V4.6.4 | Status V5.0 tahap pertama | Catatan |
|---|---|---|
| Dashboard ringkasan | API + UI dasar tersedia | Grafik belum dipindah |
| Master Barang | Create/list/edit tersedia | Hapus dan migrasi stok lama belum tersedia |
| Konversi Box/Pack/Pcs | Tersedia | Konversi barang lama terkunci jika stok atau riwayat ada |
| Barang Masuk dan Keluar | Tersedia | Atomik dengan row lock, idempotency key |
| Pembatalan | Tersedia | Tidak boleh membuat stok negatif |
| Wishlist mingguan | Tersedia | Item bebas, link Master, arsip, sebagian, terima, stok otomatis |
| Import Excel Master | Preview + import tersedia | Hanya kode baru, stok nol, maksimal 500 baris |
| Pengguna | Login + role + API tambah/list tersedia | UI admin lengkap dan reset password belum selesai |
| Kategori, Supplier, Tim | Create/list API tersedia | Edit/hapus belum selesai |
| Audit | API log tersedia | UI audit khusus belum selesai |
| Laporan PDF/Excel & Top 10 | Belum selesai | Export CSV Master tersedia sebagai pengganti sementara, BUKAN ekuivalen laporan |
| Filter riwayat/analitik lanjutan | Belum selesai | Riwayat 100 transaksi terakhir |
| Migrasi data Sheets produksi | Belum dilakukan | Perlu pemetaan dan rekonsiliasi, tidak dilakukan otomatis |
| Uji beban, pemulihan backup & deployment online | Belum diuji | Wajib sebelum produksi |

Ini merupakan **milestone fondasi V5.0**, bukan paritas fitur penuh dengan V4.6.4. V4.5 tetap sistem produksi.
