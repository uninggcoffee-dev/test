# Setup Agent Purchasing di WhatsApp

Panduan ini untuk menghubungkan agent purchasing ke WhatsApp memakai **WhatsApp Cloud API resmi dari Meta**.
Setelah jalan, tim lapangan cukup chat ke satu nomor WhatsApp, dan agent yang membalas.

## Cara kerja

```
Tim lapangan (WA) ──► Nomor WA agent ──► Server agent (webhook) ──► Claude (AI)
                                              │                        │
                                              │                ┌───────┴────────┐
                                              │                │ Google Sheets   │
                                              │                │ - Master supplier & barang
                                              │                │ - File PO bulanan proyek
                                              │                └────────────────┘
                                              ▼
                              Arif menerima tombol [Setuju] [Tolak]
                                              ▼
                    Disetujui → status PO "Sedang Proses" + draf pesan untuk supplier
                                (Arif yang mengirim ke supplier, lewat link wa.me)
```

1. Mandor kirim permintaan, misalnya: *"Butuh semen 100 sak sama besi D10 50 batang buat Rumdis, kirim Senin."*
2. Agent menanyakan data yang kurang, mencatat permintaan, lalu mencari harga dan supplier dari riwayat pembelian.
3. Agent menulis PO ke file PO bulanan proyek di Drive dengan status **Menunggu Persetujuan**.
4. Arif menerima pesan berisi ringkasan PO dengan tombol **Setuju** dan **Tolak**.
5. Kalau disetujui, status PO di Drive berubah menjadi **Sedang Proses**. Arif menerima draf pesan untuk supplier
   beserta link `wa.me` yang langsung membuka chat supplier dengan pesan siap kirim. Mandor juga diberi kabar.

### Pengaman

- **Agent tidak pernah mengirim pesan ke supplier.** Server menolak mengirim ke nomor di luar daftar tim dan Arif.
- **Hanya nomor Arif yang bisa menyetujui PO**, dan hanya lewat tombol atau teks `setuju <ID>` / `tolak <ID>`.
  Bagian ini tidak melewati AI, jadi pesan yang mencoba menipu agent tidak bisa menyetujui PO.
- Nomor yang tidak terdaftar diabaikan (tidak dibalas, tidak memakai biaya).
- Agent tidak menghapus baris lama, tidak membuat file Drive baru, dan tidak menyentuh folder Finance.

## Yang perlu disiapkan Arif

| Langkah | Siapa | Hasil |
|---|---|---|
| 1. Nomor HP baru khusus agent | Arif | Nomor yang **belum** dipakai di aplikasi WhatsApp/WA Business |
| 2. Akun Meta Business + aplikasi WhatsApp | Arif | Phone Number ID, token, app secret |
| 3. Service account Google | Arif (bisa dipandu) | Email service account (tanpa file kunci kalau di Cloud Run) |
| 4. Kunci API Claude | Arif | `ANTHROPIC_API_KEY` |
| 5. Hosting server | Arif / developer | Alamat `https://.../webhook` |
| 6. Hubungkan webhook di Meta | Arif / developer | Agent mulai membalas |

### 1. Nomor baru

Pakai SIM baru (bisa nomor prabayar biasa). Nomor ini **tidak boleh** sedang dipakai di aplikasi WhatsApp. Kalau
pernah dipakai, hapus dulu akun WhatsApp-nya di aplikasi (Setelan → Akun → Hapus akun). Nomor hanya perlu bisa
menerima SMS atau telepon untuk kode verifikasi.

### 2. Meta Business dan WhatsApp Cloud API

1. Buat atau buka akun bisnis di https://business.facebook.com.
2. Buka https://developers.facebook.com → **My Apps** → **Create App** → pilih tipe **Business** → hubungkan ke akun bisnis tadi.
3. Di aplikasi, tambahkan produk **WhatsApp**. Di menu **WhatsApp → API Setup**, tambahkan nomor baru, isi nama tampilan
   (mis. "Purchasing <nama perusahaan>"), dan verifikasi dengan kode SMS.
4. Catat **Phone number ID** (bukan nomor HP-nya) → isi ke `WA_PHONE_NUMBER_ID`.
5. Token permanen: **Business Settings → Users → System users** → tambah system user (Admin) → **Assign assets**:
   aplikasi tadi dan akun WhatsApp → **Generate token** dengan izin `whatsapp_business_messaging` dan
   `whatsapp_business_management` → isi ke `WA_TOKEN`. (Token sementara dari halaman API Setup hanya berlaku 24 jam.)
6. **App settings → Basic → App secret** → isi ke `WA_APP_SECRET`.
7. Buat kata rahasia sendiri untuk `WA_VERIFY_TOKEN` (bebas, mis. 20 huruf acak).
8. Tambahkan metode pembayaran di WhatsApp Manager. Membalas pesan yang dikirim tim dalam 24 jam gratis; yang berbayar
   adalah pesan template (dipakai hanya bila Arif tidak chat ke nomor agent dalam 24 jam terakhir).

**Template persetujuan (disarankan).** Di **WhatsApp Manager → Message templates**, buat template:
- Nama: `persetujuan_po`, kategori **Utility**, bahasa **Indonesian**
- Isi: `Ada PO baru menunggu persetujuan: {{1}} untuk {{2}}, total {{3}}. Balas pesan ini untuk melihat rincian dan tombol persetujuan.`

Begitu Arif membalas, agent otomatis mengirim rincian lengkap dengan tombol Setuju/Tolak.
Tanpa template, permintaan persetujuan tertunda sampai Arif mengirim pesan apa saja ke nomor agent.

### 3. Service account Google (akses ke spreadsheet)

1. Buka https://console.cloud.google.com → buat project (mis. `purchasing-agent`).
2. **APIs & Services → Enable APIs**: aktifkan **Google Sheets API** dan **Google Drive API**.
3. **IAM & Admin → Service accounts → Create**. Di Cloud Run **tidak perlu file kunci**: jalankan server sebagai
   service account ini (`--service-account`) dan kosongkan `GOOGLE_SERVICE_ACCOUNT_JSON`. File kunci JSON hanya
   perlu untuk hosting di luar Google Cloud. File itu rahasia: jangan dikirim di chat dan jangan masuk repo.
4. Salin email service account (`...@...iam.gserviceaccount.com`), lalu di Google Drive **bagikan sebagai Editor**:
   - spreadsheet **Master Supplier & Barang (Purchasing AI)**
   - folder **P.O YTP 917 POLMAN**, **P.O YTP 917/Polman (Paket 3)**, dan **P.O YTP Purbalingga**
   - **Jangan** bagikan folder Finance.
5. ID spreadsheet master dan ID folder diambil dari URL-nya (bagian setelah `/d/` atau `/folders/`), lalu diisi ke
   `MASTER_SHEET_ID` dan `PROJECTS_JSON` (lihat `.env.example`).

### 4. Kunci API Claude

Buat di https://platform.claude.com → **API keys**. Atur batas pengeluaran bulanan di **Billing / Limits** supaya
biaya terkendali. Isi ke `ANTHROPIC_API_KEY`.

### 5. Hosting

Server ini aplikasi Python kecil (`Dockerfile` sudah ada). Contoh di Google Cloud Run region Jakarta:

```bash
gcloud run deploy purchasing-agent --source . --region asia-southeast2 \
  --no-cpu-throttling --min-instances 1 --max-instances 1 \
  --service-account <email-service-account> \
  --set-env-vars-file env.yaml
```

- `--no-cpu-throttling` dan `--min-instances 1` wajib: pesan diproses setelah webhook dijawab, jadi server harus tetap hidup.
- Simpan rahasia (token WA, app secret, kunci API) di **Secret Manager**, bukan di file yang di-commit.
- Hosting lain (VPS, Railway, Render, Fly.io) juga bisa, asalkan punya alamat HTTPS publik.

**Cara cepat di Cloud Shell** (skrip ada di folder `deploy/`):

```bash
git clone https://github.com/uninggcoffee-dev/test && cd test
bash deploy/siapkan.sh          # aktifkan layanan, buat tempat kunci rahasia, beri akses ke akun bot
# pemilik menempel ANTHROPIC_API_KEY, WA_TOKEN, WA_APP_SECRET di Secret Manager (Add new version)
cp deploy/config.env.example deploy/config.env   # isi nomor, ID spreadsheet, ID folder
bash deploy/deploy.sh           # deploy ke Cloud Run, mencetak Callback URL untuk Meta
```

`WA_VERIFY_TOKEN` dibuat acak oleh `siapkan.sh`. Pemilik menyalinnya dari Secret Manager ke kolom Verify token di Meta.

### 6. Hubungkan webhook

Di aplikasi Meta → **WhatsApp → Configuration**:
- **Callback URL**: `https://<alamat-server>/webhook`
- **Verify token**: isi sama dengan `WA_VERIFY_TOKEN`
- Klik **Verify and save**, lalu di **Webhook fields** aktifkan **messages**.

Uji dengan mengirim "halo" dari salah satu nomor di `TEAM_NUMBERS`.

## Pengaturan (environment variable)

Lihat `.env.example`. Yang paling sering diubah:

| Variabel | Isi |
|---|---|
| `OWNER_NUMBER` | Nomor WA Arif. Satu-satunya yang bisa menyetujui PO |
| `TEAM_NUMBERS` | Nomor tim lapangan + nama, mis. `62813xxx:Budi (mandor Polman)`. Nomor di luar daftar diabaikan |
| `SUPPLIER_NUMBERS` | Nomor supplier yang boleh dihubungi bot + nama baku, mis. `62877xxx:UD Contoh`. Bot hanya tanya harga dan menawar; pesanan dikirim setelah Arif setuju |
| `RFQ_TEMPLATE` | Nama template WA untuk pesan pertama ke supplier (buat dengan `bash deploy/template.sh <WABA_ID>`). Butuh metode pembayaran di Meta |
| `PROJECTS_JSON` | Daftar proyek: kode, nama, ID folder P.O, kata proyek di nama file PO |
| `BATAS_PENAWARAN` | Di atas nilai ini, PO wajib punya pembanding harga (default Rp 5.000.000) |
| `AUTO_APPROVE_MAX` / `AUTO_APPROVE_HOURS` / `AUTO_APPROVE_DAILY` | PO kecil lolos otomatis bila Arif tidak menjawab: default sampai Rp 2.000.000, setelah 4 jam, total maks Rp 5.000.000 per hari. `AUTO_APPROVE_MAX=0` mematikannya |
| `REMIND_APPROVAL_HOURS` / `REMIND_NOTA_DAYS` | Pengingat PO belum dijawab (default 2 jam) dan nota belum dibayar (default 3 hari) |

## Batasan versi pertama

- File PO bulan berjalan harus sudah dibuat tim (agent tidak membuat file baru). Kalau belum ada, agent memberi tahu.
- Detail barang ditulis ke tab per-PO (nama tab = nomor PO) bila ada; kalau tidak, ke tab detail bulanan
  (`November 2026` / `Sheet2`); kalau tidak ada keduanya, cukup Rekap Payment.
- Pesan suara belum didukung; teks dan foto (nota, surat jalan) didukung.
- Riwayat chat singkat disimpan di server dan boleh hilang saat server di-restart; data penting tetap di Google Sheets
  (tab **Permintaan** dan **Draf PO** di spreadsheet master dibuat otomatis).

## Menjalankan tes

```bash
pip install -r requirements.txt pytest
pytest -q
```

## Tanya harga dan tawar ke supplier

1. Isi nomor WA supplier di kolom `Kontak WA` tab Supplier spreadsheet master (dibaca bot tiap 5 menit, tanpa deploy ulang). `SUPPLIER_NUMBERS` tetap bisa dipakai sebagai tambahan.
2. Buat template `tanya_harga`: `bash deploy/template.sh <WABA_ID>`, tunggu status APPROVED.
3. Pasang metode pembayaran di Meta Business (pesan pertama dari bisnis ke supplier berbayar per percakapan).
4. Deploy ulang. Penawaran dicatat di tab `Penawaran` spreadsheet master.

Aturan: bot boleh bertanya harga dan menawar (angka hanya dalam batas harga dari Arif, maksimal 2 putaran).
Bot tidak boleh memesan, menyetujui harga, atau membicarakan pembayaran; balasan yang memuat kalimat seperti itu
diganti balasan aman dan Arif diberi tahu. Pesanan final dikirim ke supplier hanya setelah Arif menekan Setuju,
dan hanya bila supplier membalas dalam 23 jam terakhir (selain itu Arif mendapat link wa.me untuk kirim sendiri).

## Nota dan pembayaran

`FINANCE_NUMBERS` berisi nomor bagian keuangan (mis. Ica). Alurnya tanpa AI:

1. Supplier mengirim nota (foto/PDF) ke bot. Bot meneruskannya ke keuangan (atau ke Arif bila belum ada nomor
   keuangan), ditautkan ke PO yang sudah disetujui dan belum dibayar untuk supplier itu. Kalau belum ada PO disetujui
   tapi ada permintaan harga terbuka, kiriman dianggap penawaran dan hanya diteruskan ke Arif.
2. Keuangan membayar sendiri, lalu mengirim foto bukti transfer ke bot dan memilih PO lewat tombol
   (atau menulis ID PO di keterangan foto, atau membalas `bayar <ID PO>`).
3. Bot mengirim bukti ke supplier (bila supplier chat dalam 23 jam terakhir), status di Rekap Payment jadi
   `Sudah dibayar`, kolom `Dibayar` di tab Draf PO terisi, dan Arif dikabari.
4. Penerima barang (`RECEIVER_NUMBERS`, mis. Alvin) mengirim foto barang / "barang datang" lalu memilih PO, atau
   membalas `terima <ID PO>`. Urutan bayar dan terima boleh mana saja; status `Sudah Selesai` dipasang setelah
   keduanya terjadi. Kalau barang diterima duluan, keuangan dikabari bahwa PO siap dibayar.
   Penerima memilih kondisi *Sesuai*, *Kurang*, atau *Rusak*. Kurang/Rusak tidak menyelesaikan PO: Arif dan keuangan
   dikabari (keuangan diminta menahan pembayaran), dan Arif menutupnya dengan `terima <ID PO>` setelah beres.

Nota dibaca Claude untuk mencocokkan total dengan PO dan rekening tujuan dengan nota sebelumnya dari supplier yang
sama. Hasilnya hanya peringatan ("TOTAL BEDA", "REKENING BERUBAH") untuk keuangan dan Arif; nomor rekening lengkap
tidak disimpan (hanya sidik jari dan 4 digit terakhir).

Hanya nomor keuangan dan Arif yang bisa menandai PO sudah dibayar, dan hanya penerima barang dan Arif yang bisa menandai barang diterima. Bot tidak pernah membayar.

## Pengingat dan PO kecil otomatis

Tiap 15 menit, jam 07.00-20.00 WIB, bot (tanpa AI) memeriksa tab Draf PO:

- PO menunggu persetujuan lebih dari 2 jam: Arif diingatkan (sekali sehari per PO).
- PO sampai Rp 2.000.000 yang 4 jam tidak dijawab Arif disetujui otomatis, selama total yang lolos otomatis hari itu
  tidak melebihi Rp 5.000.000. Arif selalu dikabari, dan keterangan di file PO menyebut "otomatis".
- Barang belum dicatat diterima setelah jam 17.00 pada tanggal janji kirim (atau jam khusus kirim malam/lembur bila
  diminta): Arif, peminta, dan penerima barang diingatkan. Pertanyaan harga ke supplier juga menyebut batas jam 17.00.
- Nota belum dibayar 3 hari: keuangan diingatkan.

Pengingat hanya sampai ke orang yang mengirim pesan ke bot dalam 24 jam terakhir (aturan WhatsApp).

## Rekap pagi, cek harga, rekam jejak supplier, dan cegah bayar dobel

- **Rekap pagi** (putaran pertama setelah jam 07.00): PO menunggu persetujuan, barang dijadwalkan datang hari itu,
  barang telat, nota belum dibayar, dan belanja yang disetujui minggu ini per proyek. Hanya PO yang lewat bot.
- **Cek harga**: saat PO diajukan, tiap barang dicocokkan ke tab `Barang` di master (semua kata nama barang ada di
  uraian dan satuannya sama). Harga yang naik lebih dari 10% dari harga terakhir muncul sebagai peringatan di pesan
  persetujuan. Setelah PO disetujui, harga terakhir/terendah/tertinggi, supplier, proyek, dan jumlah pembelian di
  tab `Barang` diperbarui. Barang yang belum ada di master tidak ditambahkan otomatis.
- **Rekam jejak supplier**: setiap barang datang dicatat di tab `Rekam Supplier` (batas kirim, waktu diterima,
  tepat waktu, kondisi). Ringkasannya ikut tampil saat agent mencari supplier.
- **Cegah bayar dobel**: nota yang sama persis dengan nota PO lain tidak dikaitkan ke PO baru, dan keuangan serta
  Arif diberi peringatan. Bukti transfer yang sama persis dengan bukti PO lain ditolak. PO yang sudah dibayar tidak
  bisa ditandai dibayar lagi. Pemeriksaan "sama persis" memakai sidik file, jadi foto ulang dari nota yang sama
  tidak terdeteksi; peringatan total/rekening dari pembacaan nota tetap berlaku.

## Laporan bulanan

Tab `Laporan YYYY-MM` di spreadsheet master berisi belanja per proyek (total, sudah dibayar/selesai, belum dibayar),
per supplier (nama baku dari tab Supplier), dan per barang (volume, total, harga terendah/tertinggi, supplier).
Sumbernya semua file PO proyek bulan itu: Rekap Payment untuk total, tab per-PO bernomor (atau tab detail bulanan)
untuk barang. PO berstatus batal/ditolak tidak dihitung, dan harga borongan (satu harga untuk beberapa barang)
tidak dipakai sebagai harga satuan.

- Diperbarui otomatis tiap pagi untuk bulan berjalan.
- Tanggal 1, laporan bulan lalu dibuat final dan ringkasannya dikirim ke Arif.
- Bisa diminta kapan saja lewat WA, mis. "laporan November 2026".
