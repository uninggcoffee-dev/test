# Agent AI Purchasing — Konstruksi

Repo ini berisi "otak" agent AI yang mengerjakan bagian purchasing (pembelian material dan alat konstruksi):
menerima permintaan dari proyek, membandingkan harga supplier WhatsApp/marketplace,
menyiapkan PO dan draf pesan, mencatat pembelian dan penerimaan barang, serta membuat laporan.

Agent **tidak pernah memesan atau mengirim pesan sendiri**. Semua pesanan harus disetujui pemilik dulu.

## Isi repo

| Lokasi | Fungsi |
|---|---|
| `CLAUDE.md` | Instruksi utama agent: peran, aturan wajib, cara memilih supplier, batas-batas |
| `docs/alur-kerja.md` | SOP langkah demi langkah dari permintaan sampai pembayaran |
| `docs/format-po-drive.md` | Format file PO di Google Drive (catatan resmi PO) yang diikuti agent |
| `data/*.csv` | Data pendukung: permintaan, penawaran, proyek |
| `templates/` | Template PO dan draf pesan WhatsApp ke supplier |
| `.claude/commands/` | Perintah cepat: `/permintaan`, `/bandingkan-harga`, `/buat-po`, `/terima-barang`, `/laporan`, `/rapikan-po` |

## Agent di WhatsApp

Folder `whatsapp_bot/` berisi server yang menghubungkan agent ke WhatsApp (WhatsApp Cloud API resmi). Tim lapangan chat ke nomor agent, Arif menyetujui PO lewat tombol di WhatsApp. Panduan setup: `docs/setup-whatsapp.md`.

## Cara mulai

1. Daftar supplier dan barang ada di spreadsheet Drive `Master Supplier & Barang (Purchasing AI)` (tidak di repo ini karena repo publik). Ganti baris contoh di `data/proyek.csv`.
2. Buka repo ini dengan Claude Code, lalu coba: `/permintaan semen 50 sak untuk proyek PRY-001, butuh Senin`.
3. Teruskan permintaan dari mandor dan balasan supplier (salin dari WhatsApp) ke agent.

PO tetap dicatat di Google Drive seperti biasa (folder `P.O YTP <proyek>`); agent butuh konektor Google Drive dan Google Sheets.
Data CSV bisa dibuka di Excel / Google Sheets.
