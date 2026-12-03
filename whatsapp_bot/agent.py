"""Agent Claude untuk satu pesan WhatsApp: memanggil tool Google Sheets lewat tool runner Anthropic SDK."""
from __future__ import annotations

import base64
import json
import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Callable, TypedDict

import anthropic
from anthropic import beta_tool

from .config import Settings
from .harga import cek_harga
from .laporan import Laporan
from .prompt import build_system
from .sheets import PENDING, Sheets, rincian_text

log = logging.getLogger(__name__)


class Item(TypedDict, total=False):
    uraian: str
    satuan: str
    volume: float
    harga: float
    keterangan: str


@dataclass
class Context:
    sender: str
    sender_name: str
    is_owner: bool
    now: datetime


def _rp(n: float) -> str:
    return "Rp " + f"{round(n):,}".replace(",", ".")


class PurchasingAgent:
    def __init__(self, settings: Settings, sheets: Sheets, notify_owner: Callable[[dict], str],
                 client: anthropic.Anthropic | None = None, desk=None):
        self.s = settings
        self.sheets = sheets
        self.desk = desk  # SupplierDesk: tanya harga & tawar ke supplier terdaftar
        self.notify_owner = notify_owner  # kirim tombol Setuju/Tolak ke Arif, kembalikan keterangan
        self.client = client or anthropic.Anthropic()
        self.system = build_system(settings.projects, settings.batas_penawaran)

    def tools(self, ctx: Context):
        s, sheets = self.s, self.sheets

        @beta_tool
        def cari_barang(kata_kunci: str) -> str:
            """Cari barang di daftar master (riwayat pembelian): harga terakhir/terendah/tertinggi, supplier, tanggal.

            Args:
                kata_kunci: Nama barang atau sebagian, mis. "besi ulir 10" atau "semen".
            """
            rows = sheets.cari_barang(kata_kunci)
            return json.dumps(rows, ensure_ascii=False, default=str) if rows else "Tidak ada barang yang cocok."

        @beta_tool
        def cari_supplier(kata_kunci: str) -> str:
            """Cari supplier di daftar master: nama baku, jenis, barang utama, total belanja, kontak, catatan.

            Args:
                kata_kunci: Nama supplier atau jenis barang, mis. "fajar" atau "scaffolding".
            """
            rows = sheets.cari_supplier(kata_kunci)
            return json.dumps(rows, ensure_ascii=False, default=str) if rows else "Tidak ada supplier yang cocok."

        @beta_tool
        def catat_permintaan(proyek: str, barang: str, tanggal_butuh: str, lokasi_kirim: str,
                             catatan: str = "") -> str:
            """Catat permintaan barang dari lapangan setelah datanya lengkap. Kembalikan ID permintaan.

            Args:
                proyek: Kode atau nama proyek dari daftar PROYEK AKTIF.
                barang: Daftar barang lengkap dengan spesifikasi, jumlah, dan satuan.
                tanggal_butuh: Tanggal barang dibutuhkan di lokasi (YYYY-MM-DD).
                lokasi_kirim: Alamat atau lokasi pengiriman.
                catatan: Catatan tambahan (opsional).
            """
            p = s.project(proyek)
            if not p:
                return f"Proyek '{proyek}' tidak dikenal. Pilihan: " + ", ".join(x.kode for x in s.projects)
            rid = sheets.catat_permintaan(p.nama, ctx.sender_name, ctx.sender, barang, tanggal_butuh,
                                          lokasi_kirim, catatan, ctx.now)
            return f"Permintaan tercatat dengan ID {rid}."

        @beta_tool
        def ajukan_po(proyek: str, vendor: str, items: list[Item], pembanding: str, pesan_supplier: str,
                      id_permintaan: str = "", ongkir: float = 0, janji_kirim: str = "") -> str:
            """Tulis PO ke file PO bulanan proyek (status Menunggu Persetujuan) dan kirim permintaan persetujuan ke Arif.
            Pakai hanya setelah supplier dan harga jelas. Tool ini TIDAK menghubungi supplier.

            Args:
                proyek: Kode atau nama proyek.
                vendor: Nama supplier baku (dari cari_supplier).
                items: Barang: uraian (nama + spesifikasi), satuan, volume (jumlah), harga (harga satuan Rupiah), keterangan (opsional).
                pembanding: Ringkasan pembanding harga dari supplier lain, atau alasan bila hanya satu supplier.
                pesan_supplier: Pesan pesanan WhatsApp yang sopan untuk supplier (barang, jumlah, harga sepakat, alamat kirim, tanggal, cara bayar). Pesan ini baru dikirim ke supplier SETELAH Arif menekan Setuju.
                id_permintaan: ID permintaan terkait (opsional).
                ongkir: Ongkos kirim dalam Rupiah (opsional).
                janji_kirim: Tanggal supplier berjanji barang sampai (YYYY-MM-DD, artinya sebelum jam 17.00), kalau sudah disepakati. Tulis "YYYY-MM-DD HH:MM" hanya untuk kiriman malam yang khusus diminta (lembur). Dipakai untuk pengingat barang telat.
            """
            p = s.project(proyek)
            if not p:
                return f"Proyek '{proyek}' tidak dikenal. Pilihan: " + ", ".join(x.kode for x in s.projects)
            clean: list[dict] = []
            for it in items:
                if not it.get("uraian") or not it.get("volume") or it.get("harga") in (None, ""):
                    return "Setiap barang wajib punya uraian, volume, dan harga."
                clean.append({k: it.get(k, "") for k in ("uraian", "satuan", "volume", "harga", "keterangan")})
            if ongkir:
                clean.append({"uraian": "Ongkos kirim", "satuan": "", "volume": 1, "harga": ongkir, "keterangan": ""})
            total = sum(float(i["harga"]) * float(i["volume"]) for i in clean)
            if total > s.batas_penawaran and len((pembanding or "").strip()) < 10:
                return (f"Total {_rp(total)} di atas {_rp(s.batas_penawaran)}: isi pembanding harga dari minimal "
                        "2 supplier, atau alasan kenapa hanya ada satu supplier.")
            try:
                naik, cocok = cek_harga(clean, sheets.barang_master())
            except Exception:
                log.warning("Cek harga master gagal", exc_info=True)
                naik, cocok = [], []
            ket = f"Diajukan agent untuk {ctx.sender_name}" + (f" ({id_permintaan})" if id_permintaan else "")
            try:
                res = sheets.tulis_po(p, ctx.now, vendor, clean, ket)
            except LookupError as e:
                return f"Gagal menulis PO: {e}"
            draf_id = f"{p.kode}-{ctx.now:%Y%m}-{res['no']}"
            draf = {
                "ID": draf_id, "Dibuat": ctx.now.strftime("%Y-%m-%d %H:%M"), "Proyek": p.nama,
                "File PO": res["file"], "File ID": res["file_id"], "No PO": res["no"], "Vendor": vendor,
                "Total": res["total"], "Rincian": rincian_text(clean), "Pembanding": pembanding,
                "Peminta": ctx.sender_name, "Nomor peminta": ctx.sender, "Status": PENDING,
                "Draf pesan supplier": pesan_supplier, "Notif terkirim": "", "Diputuskan": "",
                "Janji kirim": janji_kirim, "Peringatan harga": "\n".join(naik),
                "Harga master": json.dumps(cocok, ensure_ascii=False) if cocok else "",
            }
            sheets.tambah_draf(draf)
            info = self.notify_owner(draf)
            return (f"PO no {res['no']} ditulis di {res['file']} ({res['detail']}) dengan status {PENDING}. "
                    f"ID persetujuan {draf_id}. {info}" + ("\n" + "\n".join(naik) if naik else ""))

        @beta_tool
        def status_po(proyek: str = "") -> str:
            """Daftar PO yang diajukan agent beserta statusnya (menunggu persetujuan, disetujui, ditolak).

            Args:
                proyek: Kode/nama proyek untuk menyaring (opsional).
            """
            p = s.project(proyek) if proyek else None
            rows = [d for d in sheets.daftar_draf(status=None) if not p or d["Proyek"] == p.nama]
            keep = ("ID", "Dibuat", "Proyek", "No PO", "Vendor", "Total", "Status", "Peminta", "Diputuskan")
            return json.dumps([{k: d[k] for k in keep} for d in rows[-20:]], ensure_ascii=False) or "Belum ada PO."

        @beta_tool
        def rekap_po(proyek: str, bulan: str = "") -> str:
            """Baca tab Rekap Payment dari file PO bulanan proyek (tanggal, vendor, total, status, keterangan).

            Args:
                proyek: Kode atau nama proyek.
                bulan: Bulan dalam format YYYY-MM (kosong = bulan ini).
            """
            p = s.project(proyek)
            if not p:
                return f"Proyek '{proyek}' tidak dikenal."
            when = datetime.strptime(bulan + "-01", "%Y-%m-%d").date() if bulan else ctx.now.date()
            return json.dumps(sheets.rekap_bulan(p, when), ensure_ascii=False)

        @beta_tool
        def laporan_bulanan(bulan: str = "") -> str:
            """Buat/perbarui laporan pembelian bulanan (per proyek, per supplier, per barang) di spreadsheet master,
            dari semua file PO proyek. Kembalikan ringkasan dan link.

            Args:
                bulan: Bulan dalam format YYYY-MM (kosong = bulan ini).
            """
            try:
                when = datetime.strptime(bulan + "-01", "%Y-%m-%d") if bulan else ctx.now
            except ValueError:
                return "Format bulan harus YYYY-MM, mis. 2026-11."
            teks, _ = Laporan(s, sheets).buat(when.year, when.month, ctx.now)
            return teks

        tools = [cari_barang, cari_supplier, catat_permintaan, ajukan_po, status_po, rekap_po, laporan_bulanan]
        desk = self.desk
        if desk is None:
            return tools

        @beta_tool
        def tanya_harga(proyek: str, suppliers: list[str], barang: str, lokasi_kirim: str, tanggal_butuh: str,
                        id_permintaan: str = "", batas_harga_total: float = 0) -> str:
            """Kirim pertanyaan harga lewat WhatsApp ke supplier terdaftar. Ini hanya bertanya harga, BUKAN memesan.
            Supplier yang nomornya belum didaftarkan Arif akan dilewati.

            Args:
                proyek: Kode atau nama proyek.
                suppliers: Nama supplier baku (dari cari_supplier), sebaiknya 2-3 supplier.
                barang: Daftar barang lengkap dengan spesifikasi, jumlah, dan satuan, satu barang per baris.
                lokasi_kirim: Alamat atau lokasi pengiriman.
                tanggal_butuh: Tanggal barang dibutuhkan (YYYY-MM-DD); barang harus sampai sebelum jam 17.00. Tulis "YYYY-MM-DD HH:MM" hanya kalau peminta khusus minta kirim malam (lembur).
                id_permintaan: ID permintaan terkait (REQ-...), kalau ada.
                batas_harga_total: Batas harga total (barang + ongkir) untuk menawar. Hanya dipakai kalau Arif sendiri yang menyebutkannya; 0 kalau tidak ada.
            """
            p = s.project(proyek)
            if not p:
                return f"Proyek '{proyek}' tidak dikenal. Pilihan: " + ", ".join(x.kode for x in s.projects)
            batas = batas_harga_total if (ctx.is_owner and batas_harga_total) else None
            return desk.tanya_harga(ctx.now, p.nama, id_permintaan, suppliers, barang, lokasi_kirim, tanggal_butuh,
                                    ctx.sender_name, ctx.sender, batas)

        @beta_tool
        def lihat_penawaran(id_permintaan: str = "", proyek: str = "") -> str:
            """Lihat penawaran yang sudah masuk dari supplier (hasil tanya harga dan tawar) untuk dibandingkan.

            Args:
                id_permintaan: ID permintaan (REQ-...) untuk menyaring (opsional).
                proyek: Kode/nama proyek untuk menyaring (opsional).
            """
            p = s.project(proyek) if proyek else None
            rows = desk.ringkas(id_permintaan, p.nama if p else "")
            if not ctx.is_owner:
                for r in rows:
                    r.pop("Harga maks", None)
            return json.dumps(rows, ensure_ascii=False) if rows else "Belum ada penawaran."

        tools += [tanya_harga, lihat_penawaran]
        if ctx.is_owner:
            @beta_tool
            def atur_batas_tawar(id_penawaran: str, batas_harga_total: float) -> str:
                """Atur batas harga total (barang + ongkir) yang boleh dipakai bot saat menawar satu supplier. Hanya untuk Arif.

                Args:
                    id_penawaran: ID permintaan harga (TH-...).
                    batas_harga_total: Batas harga total dalam Rupiah.
                """
                return desk.atur_batas(id_penawaran, batas_harga_total)

            tools.append(atur_batas_tawar)
        return tools

    def reply(self, ctx: Context, history: list[dict], text: str, image: tuple[bytes, str] | None = None) -> str:
        peran = "Arif (pemilik, satu-satunya yang menyetujui PO)" if ctx.is_owner else "tim lapangan"
        header = f"[Pesan WhatsApp dari {ctx.sender_name} ({peran}), {ctx.now:%A %d-%m-%Y %H:%M}]\n"
        content: list[dict] = []
        if image:
            data, mime = image
            content.append({"type": "image", "source": {"type": "base64", "media_type": mime,
                                                         "data": base64.b64encode(data).decode()}})
        content.append({"type": "text", "text": header + (text or "(foto tanpa keterangan)")})
        messages = [*history, {"role": "user", "content": content}]

        runner = self.client.beta.messages.tool_runner(
            model=self.s.claude_model,
            max_tokens=16000,
            system=self.system,
            tools=self.tools(ctx),
            messages=messages,
            thinking={"type": "adaptive"},
            output_config={"effort": "medium"},
            cache_control={"type": "ephemeral"},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            max_iterations=12,
        )
        final = runner.until_done()
        if final.stop_reason == "refusal":
            return "Maaf, permintaan ini tidak bisa aku proses. Coba tulis ulang dengan lebih jelas, atau hubungi Arif."
        out = "\n".join(b.text for b in final.content if getattr(b, "type", "") == "text").strip()
        return out or "Maaf, aku belum bisa menjawab. Coba kirim ulang pesannya."
