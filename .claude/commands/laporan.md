---
description: Laporan pembelian per proyek / per periode dari file PO di Google Drive
---
Buat laporan purchasing untuk: $ARGUMENTS (kosong = bulan berjalan, semua proyek).

Ambil data dari tab Rekap Payment dan detail di file PO Google Drive setiap proyek. Isi laporan:
1. Total PO per proyek, dibandingkan `anggaran_material` di `data/proyek.csv`.
2. Total per vendor dan 10 barang dengan pengeluaran terbesar.
3. PO yang belum `Sudah Selesai` (sedang proses, DP, sisa utang).
4. Temuan yang perlu dirapikan (lihat `/rapikan-po`).
5. Barang di bawah stok minimum (`data/stok.csv`).
6. Barang yang harganya naik > 10% dibanding bulan sebelumnya.
