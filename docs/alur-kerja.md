# Alur Kerja Purchasing (SOP)

Panduan langkah demi langkah untuk agent AI. Aturan wajib ada di `CLAUDE.md`.

## A. Permintaan barang masuk

1. Terima permintaan dari mandor/pengawas (bisa diteruskan dari WhatsApp oleh Arif).
2. Pastikan lengkap: **nama barang, spesifikasi, jumlah, satuan, proyek, lokasi kirim, tanggal dibutuhkan**.
   Kalau ada yang kurang, tanyakan sebelum lanjut.
3. Cocokkan ke tab Barang di spreadsheet Drive `Master Supplier & Barang (Purchasing AI)`. Kalau belum terdaftar, tambahkan baris di paling bawah (kode baru: `MAT-xxx` untuk
   material, `ALT-xxx` untuk alat, `JSA-xxx` untuk jasa/sewa).
4. Tambahkan baris di `data/permintaan.csv` dengan status `baru`.

## B. Cek stok

1. Hitung stok saat ini dari `data/stok.csv` (masuk − keluar).
2. Kalau stok cukup: catat `keluar` ke proyek tujuan, ubah status permintaan menjadi `dipenuhi_dari_stok`.
3. Kalau kurang: jumlah yang dibeli = kebutuhan − stok + (stok minimum jika perlu diisi ulang).
   Ubah status permintaan menjadi `perlu_dibeli`.
4. Setiap kali cek stok, laporkan juga barang lain yang sudah **di bawah stok minimum**.

## C. Cari dan bandingkan harga

1. Lihat supplier yang menjual barang tersebut di tab Supplier dan tab Barang (kolom supplier terakhir/lain) spreadsheet Drive `Master Supplier & Barang (Purchasing AI)`.
2. Untuk supplier WhatsApp: siapkan draf pesan **permintaan penawaran** (`templates/wa-minta-penawaran.md`).
   Arif yang mengirim, lalu meneruskan balasan supplier ke agent.
3. Untuk marketplace: catat link produk, harga, ongkir ke lokasi proyek, rating toko.
4. Masukkan semua harga ke `data/penawaran.csv`.
5. Bandingkan (lihat `CLAUDE.md` bagian 5) dan tulis rekomendasi.
6. Periksa harga terakhir barang yang sama di file PO bulan-bulan sebelumnya (Google Drive). Kalau naik > 10%, beri peringatan.
7. Periksa anggaran proyek di `data/proyek.csv`. Kalau sudah > 90% terpakai, beri peringatan.

## D. Buat PO dan minta persetujuan

1. Buka spreadsheet PO bulan berjalan untuk proyek tersebut di Google Drive (`docs/format-po-drive.md`).
   Nomor PO = nomor urut berikutnya di tab Rekap Payment.
2. Tambahkan baris di Rekap Payment (Tanggal, Nama Vendor, Total P.O) dengan status `Menunggu Persetujuan`,
   dan baris barang di tab detail bulanan. Kalau barangnya banyak, buat juga tab per-PO dengan nama = nomor PO
   (minta izin dulu sebelum menambah tab).
3. Siapkan draf pesan pesanan (`templates/wa-pesanan.md`) atau ringkasan checkout marketplace.
   `templates/po.md` dipakai bila supplier minta dokumen PO.
4. Kirim ringkasan ke Arif dalam format:

   ```
   PERSETUJUAN PO No. 17 — PO NOVEMBER <PROYEK> 2026
   Proyek   : Rumah Bpk. Budi
   Barang   : Semen Tiga Roda 50 kg × 100 sak
   Supplier : TB Sumber Jaya (WA)
   Total    : Rp 6.700.000 (termasuk ongkir)
   Pembanding: TB Maju Rp 6.950.000, Tokopedia Rp 7.100.000
   Butuh    : 2026-12-03
   Balas "setuju" untuk lanjut.
   ```

5. **Tunggu persetujuan.** Jangan lanjut tanpa jawaban "setuju" dari Arif.

## E. Pemesanan

1. Setelah disetujui, berikan draf pesan final ke Arif.
2. Setelah Arif mengonfirmasi sudah mengirim / checkout, ubah status menjadi `Sedang Proses` dan catat janji kirim
   di Keterangan.
3. Kalau lewat tanggal janji kirim, siapkan draf pesan follow-up (`templates/wa-follow-up.md`).

## F. Penerimaan barang

1. Saat barang datang, minta data: jumlah diterima, kondisi, foto surat jalan/nota (disimpan di luar repo).
2. Bandingkan dengan PO di Drive. Kalau kurang/rusak/retur: tulis di kolom catatan baris barang (mis. `Retur`)
   dan di Keterangan Rekap Payment, siapkan draf komplain.
3. Kalau nota berbeda dari PO, sesuaikan tab per-PO dan pastikan totalnya sama dengan Rekap Payment.
4. Tambahkan baris `masuk` di `data/stok.csv`, lalu `keluar` ke proyek jika langsung dipakai di sana.

## G. Pembayaran

1. Ubah status di Rekap Payment: `Sedang Proses (DP x dari y)` → `Sudah dibayar` → `Sudah Selesai`
   (setelah lunas **dan** barang diterima).
2. Kalau tempo / DP, tulis sisa dan jatuh temponya di Keterangan dan ingatkan Arif 3 hari sebelumnya.
3. Cocokkan dengan catatan di folder Finance. Kalau nama penerima berbeda atau tercatat dua kali, tulis di Keterangan.

## H. Laporan

- **Mingguan**: PO yang masih terbuka, barang belum datang, stok di bawah minimum, tagihan jatuh tempo.
- **Bulanan**: total pembelian per proyek, per kategori, per supplier; perbandingan dengan anggaran;
  barang yang harganya naik.
