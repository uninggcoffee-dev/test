---
description: Catat permintaan barang baru dari proyek/lapangan
---
Catat permintaan barang berikut: $ARGUMENTS

Ikuti `docs/alur-kerja.md` bagian A dan B:
1. Pastikan data lengkap (barang, spesifikasi, jumlah, satuan, proyek, lokasi kirim, tanggal butuh). Tanyakan yang kurang.
2. Cocokkan atau tambahkan barang di tab Barang (spreadsheet Drive `Master Supplier & Barang (Purchasing AI)`).
3. Tambahkan baris di `data/permintaan.csv` (id `REQ-YYYYMMDD-NN`).
4. Ubah status menjadi `perlu_dibeli` dan laporkan ringkasannya. Tidak ada cek stok (tim tidak mencatat stok).
