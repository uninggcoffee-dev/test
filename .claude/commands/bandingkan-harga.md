---
description: Bandingkan penawaran supplier untuk satu permintaan dan beri rekomendasi
---
Bandingkan penawaran untuk permintaan: $ARGUMENTS

1. Ambil semua baris terkait di `data/penawaran.csv`. Kalau kurang dari 2 dan total > Rp 5.000.000,
   siapkan draf WA minta penawaran (`templates/wa-minta-penawaran.md`) untuk supplier lain di tab Supplier (spreadsheet Drive `Master Supplier & Barang (Purchasing AI)`).
2. Bandingkan sesuai `CLAUDE.md` bagian 5 (spesifikasi, total sampai lokasi, waktu kirim, rating, cara bayar).
3. Cek kenaikan harga vs pembelian terakhir dan sisa anggaran proyek.
4. Tampilkan tabel perbandingan dan satu rekomendasi beserta alasannya.
