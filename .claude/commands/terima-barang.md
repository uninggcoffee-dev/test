---
description: Catat barang yang datang dan masukkan ke stok
---
Catat penerimaan barang: $ARGUMENTS

Ikuti `docs/alur-kerja.md` bagian F:
1. Cocokkan dengan PO di `data/pembelian.csv` (jumlah & spesifikasi).
2. Tambahkan baris `masuk` di `data/stok.csv` (dan `keluar` ke proyek bila langsung dipakai).
3. Ubah status PO menjadi `diterima` atau `diterima_sebagian`. Kalau ada kekurangan/kerusakan,
   siapkan draf komplain dari `templates/wa-follow-up.md`.
