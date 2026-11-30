# Format Pencatatan PO di Google Drive

PO **tidak** dicatat di repo ini. Catatan resmi PO ada di **Google Drive** (Google Sheets) dan agent wajib
mengikuti format yang sudah dipakai tim. Agent membaca dan menulis ke sana lewat konektor Google Drive / Google Sheets.

## Struktur folder

```
<Nama Proyek>                      ← folder proyek, mis. "<kode> / <lokasi>"
├── P.O YTP <proyek>               ← semua file PO proyek ini
│   ├── PO <BULAN> <PROYEK> <TAHUN>   ← satu spreadsheet per bulan, mis. "PO NOVEMBER <LOKASI> 2026"
│   └── ...
└── Finance YTP <proyek>           ← catatan finance (dipakai untuk mencocokkan pembayaran, jangan diubah)
```

Cari file dengan pencarian judul (mis. `title contains 'PO NOVEMBER'` + nama proyek). Kalau file bulan berjalan
belum ada, **jangan buat sendiri**: minta Arif membuatnya (atau minta izin untuk menyalin file bulan sebelumnya).
Setiap proyek/paket punya folder sendiri dan **file bulanan sendiri**. Meskipun kode proyeknya sama
(mis. satu kode dengan beberapa paket), PO tiap paket dicatat di folder paket itu, jangan digabung.
File berakhiran `- REVISI` adalah versi yang sudah dirapikan; utamakan file itu kalau ada.

## Isi satu spreadsheet bulanan

### Tab 1 — Rekap Payment (`Rekap Payment <tahun>` / `REKAP PAYMENT <BULAN> <TAHUN>`)

Satu baris per PO.

| Kolom | Isi |
|---|---|
| No | Nomor urut PO dalam bulan itu (1, 2, 3, …). Ini juga **nomor PO** |
| Tanggal | `DD-MM-YY` atau `DD/MM/YY` (ikuti yang sudah dipakai di file) |
| Nama Vendor | Nama toko / orang, tambahkan kontak dalam kurung bila ada, mis. `TB Contoh (Budi)` |
| Total P.O | Rupiah, format ` Rp 2.000.000 ` |
| Status / Sudah Selesai | Lihat daftar status di bawah |
| Keterangan | Catatan: selisih nota, nama di Finance berbeda, DP, retur, dll. |

### Tab 2 — Detail bulanan (`November 2026` / `Sheet2`)

Satu baris per barang. Baris lanjutan untuk PO yang sama dibiarkan kosong di kolom NO.

Format standar (**dipakai untuk file baru**):

| NO. | URAIAN | SATUAN | VOLUME | NAMA VENDOR | KETERANGAN | HARGA | TOTAL | Tanggal |
|---|---|---|---|---|---|---|---|---|

Format lama: sama tapi **tanpa** kolom `NAMA VENDOR`; nama vendor ditulis di kolom `KETERANGAN`.
Saat menambah baris ke file yang sudah ada, **ikuti kolom file itu**, jangan menambah kolom baru tanpa izin.

- `HARGA` = harga satuan, `TOTAL` = HARGA × VOLUME (untuk jasa/sewa borongan boleh HARGA = TOTAL).
- Satuan yang sering dipakai: batang, lembar, roll, pcs, kg, set, ikat, m3, sak.

### Tab per-PO (opsional, nama tab = nomor PO, mis. `10`, `11`)

Dipakai bila satu PO berisi banyak barang (mis. nota toko bangunan). Kolom sama dengan detail bulanan,
ditambah kolom catatan (mis. `Retur`), dan baris terakhir `TOTAL`. Di tab detail bulanan cukup ditulis
satu baris `Material` dengan total PO tersebut.

**Tab `TEMPLATE`.** Kalau file bulanan tidak punya tab detail bulanan (seperti file Polman, yang memakai tab per
tanggal), agent menyalin tab `TEMPLATE` menjadi tab per-PO baru bernama nomor PO. Isinya kolom NO., URAIAN,
SATUAN, VOLUME, KETERANGAN (nama supplier), HARGA, TOTAL (rumus `=VOLUME*HARGA`), Tanggal, lalu baris `TOTAL`.
`Total P.O` di Rekap Payment diisi rumus yang menunjuk sel TOTAL tab itu, sama seperti cara tim.

**Cek wajib:** jumlah TOTAL di tab per-PO harus sama dengan `Total P.O` di Rekap Payment.
Kalau beda, tulis di Keterangan (contoh: "Rincian di tab 11 berjumlah RpX, selisih RpY. Cek nota").

## Status yang dipakai

| Status | Arti |
|---|---|
| `Menunggu Persetujuan` | PO sudah disiapkan agent, belum disetujui Arif (status baru dari agent) |
| `Sedang Proses` | Sudah dipesan / DP, belum lunas atau barang belum lengkap. Tulis rinciannya, mis. `Sedang Proses (DP 5 jt dari 10 jt)` |
| `Sudah dibayar` | Sudah dibayar, barang belum dipastikan diterima lengkap |
| `Sudah Selesai` | Sudah dibayar dan barang diterima |

## Hal yang sering perlu dirapikan (agent harus mengecek)

- Ejaan vendor diseragamkan (mis. `Shoppe` → `Shopee`).
- Nama vendor kosong → tandai `PERLU DILENGKAPI` di Keterangan.
- Nama penerima di Finance berbeda dari vendor (mis. ekspedisi, rekening pribadi) → tulis `Di Finance tercatat: …`.
- Pembayaran tercatat dua kali di Finance → tulis `Cek dobel`.
- Kasbon / uang muka pekerja **bukan pembelian** → tandai di Keterangan.
