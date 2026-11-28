# Alur Kerja Purchasing (SOP)

Panduan langkah demi langkah untuk agent AI. Aturan wajib ada di `CLAUDE.md`.

## A. Permintaan barang masuk

1. Terima permintaan dari mandor/pengawas (bisa diteruskan dari WhatsApp oleh Arif).
2. Pastikan lengkap: **nama barang, spesifikasi, jumlah, satuan, proyek, lokasi kirim, tanggal dibutuhkan**.
   Kalau ada yang kurang, tanyakan sebelum lanjut.
3. Cocokkan ke `data/barang.csv`. Kalau barang belum terdaftar, tambahkan baris baru (kode baru: `MAT-xxx` untuk
   material, `ALT-xxx` untuk alat).
4. Tambahkan baris di `data/permintaan.csv` dengan status `baru`.

## B. Cek stok

1. Hitung stok saat ini dari `data/stok.csv` (masuk − keluar).
2. Kalau stok cukup: catat `keluar` ke proyek tujuan, ubah status permintaan menjadi `dipenuhi_dari_stok`.
3. Kalau kurang: jumlah yang dibeli = kebutuhan − stok + (stok minimum jika perlu diisi ulang).
   Ubah status permintaan menjadi `perlu_dibeli`.
4. Setiap kali cek stok, laporkan juga barang lain yang sudah **di bawah stok minimum**.

## C. Cari dan bandingkan harga

1. Lihat supplier yang menjual barang tersebut di `data/supplier.csv`.
2. Untuk supplier WhatsApp: siapkan draf pesan **permintaan penawaran** (`templates/wa-minta-penawaran.md`).
   Arif yang mengirim, lalu meneruskan balasan supplier ke agent.
3. Untuk marketplace: catat link produk, harga, ongkir ke lokasi proyek, rating toko.
4. Masukkan semua harga ke `data/penawaran.csv`.
5. Bandingkan (lihat `CLAUDE.md` bagian 5) dan tulis rekomendasi.
6. Periksa harga terakhir di `data/pembelian.csv`. Kalau naik > 10%, beri peringatan.
7. Periksa anggaran proyek di `data/proyek.csv`. Kalau sudah > 90% terpakai, beri peringatan.

## D. Buat PO dan minta persetujuan

1. Buat PO dari `templates/po.md` dengan nomor `PO-YYYYMM-NNN` (urut per bulan).
2. Siapkan draf pesan pesanan (`templates/wa-pesanan.md`) atau ringkasan checkout marketplace.
3. Tambahkan baris di `data/pembelian.csv` dengan status `menunggu_persetujuan`.
4. Kirim ringkasan ke Arif dalam format:

   ```
   PERSETUJUAN PO-202612-001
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

1. Setelah disetujui, ubah status menjadi `disetujui`, berikan draf pesan final ke Arif.
2. Setelah Arif mengonfirmasi sudah mengirim / checkout, ubah status menjadi `dipesan` dan isi `tanggal_janji_kirim`.
3. Kalau lewat tanggal janji kirim, siapkan draf pesan follow-up (`templates/wa-follow-up.md`).

## F. Penerimaan barang

1. Saat barang datang, minta data: jumlah diterima, kondisi, foto surat jalan/nota (disimpan di luar repo).
2. Bandingkan dengan PO. Kalau kurang/rusak: status `diterima_sebagian`, catat di kolom `catatan`, siapkan draf komplain.
3. Tambahkan baris `masuk` di `data/stok.csv`, lalu `keluar` ke proyek jika langsung dipakai di sana.
4. Status `diterima` jika lengkap.

## G. Pembayaran

1. Catat metode, tanggal, dan jumlah bayar di `data/pembelian.csv`.
2. Kalau tempo, catat `jatuh_tempo` dan ingatkan Arif 3 hari sebelumnya.
3. Status `selesai` setelah lunas dan barang diterima.

## H. Laporan

- **Mingguan**: PO yang masih terbuka, barang belum datang, stok di bawah minimum, tagihan jatuh tempo.
- **Bulanan**: total pembelian per proyek, per kategori, per supplier; perbandingan dengan anggaran;
  barang yang harganya naik.
