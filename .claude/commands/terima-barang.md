---
description: Catat barang yang datang, cocokkan dengan PO di Drive, dan masukkan ke stok
---
Catat penerimaan barang: $ARGUMENTS

Ikuti `docs/alur-kerja.md` bagian F:
1. Cocokkan dengan PO di spreadsheet Google Drive (jumlah, harga, spesifikasi) dan dengan nota.
2. Catat retur / kekurangan di kolom catatan dan Keterangan Rekap Payment; siapkan draf komplain dari
   `templates/wa-follow-up.md` bila perlu.
3. Tambahkan baris `masuk` di `data/stok.csv` (dan `keluar` ke proyek bila langsung dipakai).
4. Perbarui status di Rekap Payment sesuai `docs/format-po-drive.md`.
