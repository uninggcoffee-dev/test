"""Alur nota dan pembayaran (permintaan Arif, 2026-12-01), sengaja TANPA AI:

1. Supplier mengirim nota (foto/PDF) ke bot -> bot meneruskannya ke bagian keuangan (Ica) dan Arif,
   ditautkan ke PO yang sudah disetujui untuk supplier itu.
2. Ica membayar sendiri (bot tidak pernah membayar), lalu mengirim bukti transfer (foto/PDF) ke bot.
3. Ica memilih PO lewat tombol (atau menulis ID PO di keterangan foto) -> bot mengirim bukti transfer ke supplier,
   status di Rekap Payment jadi "Sudah dibayar", dan Arif dikabari.
4. Penerima barang (Alvin) mengonfirmasi barang diterima. Urutan bayar/terima boleh mana saja: status
   "Sudah Selesai" baru dipasang setelah PO sudah dibayar DAN barangnya diterima.

Hanya nomor keuangan dan Arif yang bisa menandai PO sudah dibayar; hanya penerima barang dan Arif yang bisa
menandai barang diterima.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from datetime import datetime

from .kirim import batas_kirim
from .nota import cek_nota

log = logging.getLogger(__name__)

APPROVED = "Disetujui"
DONE = "Selesai"
REKAP_DONE = "Sudah Selesai"
REKAP_PAID = "Sudah dibayar"
REKAP_PROCESS = "Sedang Proses"
WINDOW_SECONDS = 23 * 3600
ID_RE = re.compile(r"\b([A-Za-z0-9]+-\d{6}-\d+)\b")


def _rp(n) -> str:
    try:
        return "Rp " + f"{round(float(n)):,}".replace(",", ".")
    except (TypeError, ValueError):
        return str(n or "-")


def sidik_file(data: bytes) -> str:
    """Sidik jari file: file yang sama persis menghasilkan sidik yang sama."""
    return hashlib.sha256(data or b"").hexdigest()[:16]


def parse_pay_button(button_id: str | None) -> str | None:
    if button_id and button_id.startswith("bayar:"):
        return button_id.partition(":")[2] or None
    return None


def parse_receive_button(button_id: str | None) -> str | None:
    if button_id and button_id.startswith("terima:"):
        return button_id.partition(":")[2] or None
    return None


KONDISI = {"trm_ok": "sesuai", "trm_kurang": "kurang", "trm_rusak": "rusak"}


def parse_condition_button(button_id: str | None) -> tuple[str, str] | None:
    """('trm_ok:ID' / 'trm_kurang:ID' / 'trm_rusak:ID') -> (kondisi, ID)."""
    if button_id and ":" in button_id:
        kind, _, did = button_id.partition(":")
        if kind in KONDISI and did:
            return KONDISI[kind], did
    return None


def diterima_ok(d: dict) -> bool:
    """Barang diterima lengkap & baik (bukan kosong dan bukan catatan MASALAH)."""
    v = str(d.get("Diterima") or "")
    return bool(v) and not v.startswith("MASALAH")


class Payments:
    def __init__(self, settings, sheets, wa, store, notify_internal, reader=None):
        self.s, self.sheets, self.wa, self.store = settings, sheets, wa, store
        self.notify_internal = notify_internal
        self.reader = reader  # NotaReader (opsional): baca nota untuk dicocokkan dengan PO

    # ------------------------------------------------------------------ helpers
    def _unpaid(self, vendor: str | None = None) -> list[dict]:
        rows = [d for d in self.sheets.daftar_draf(APPROVED) if not d.get("Dibayar")]
        if vendor:
            rows = [d for d in rows if d["Vendor"].strip().lower() == vendor.strip().lower()]
        return rows

    def _copy_media(self, media: dict, with_data: bool = False):
        """Unduh media dari Meta lalu unggah ulang supaya bisa diteruskan ke nomor lain."""
        data, mime = self.wa.download_media(media["id"])
        new_id = self.wa.upload_media(data, mime or media.get("mime", ""), media.get("filename") or "nota")
        out = {"id": new_id, "kind": media["kind"], "mime": mime, "filename": media.get("filename", "")}
        return (out, data) if with_data else out

    def _nota_lama(self, vendor: str, kecuali: str) -> list[dict]:
        out = []
        for d in self.sheets.daftar_draf(None):
            if d["Vendor"].strip().lower() == vendor.strip().lower() and d.get("Nota") and d["ID"] != kecuali:
                try:
                    out.append(json.loads(d["Nota"]))
                except (TypeError, ValueError):
                    pass
        return out

    def _sudah_dipakai(self, kolom: str, sidik: str) -> dict | None:
        """PO lain yang sudah memakai file yang sama persis (nota atau bukti transfer)."""
        for d in self.sheets.daftar_draf(None):
            v = d.get(kolom) or ""
            if kolom == "Nota":
                try:
                    v = json.loads(v).get("sidik", "") if v else ""
                except (TypeError, ValueError, AttributeError):
                    v = ""
            if v and v == sidik:
                return d
        return None

    def _finance_targets(self) -> list[str]:
        return list(self.s.finance) or [self.s.owner_number]

    # ------------------------------------------------------------------ 1. nota dari supplier
    def nota_dari_supplier(self, number: str, name: str, msg: dict, now: datetime) -> str:
        media, data = self._copy_media(msg["media"], with_data=True)
        stamp = now.strftime("%Y-%m-%d %H:%M")
        sidik = sidik_file(data)
        lama = self._sudah_dipakai("Nota", sidik)
        if lama:
            status = "SUDAH DIBAYAR" if lama.get("Dibayar") else "belum dibayar"
            pesan = (f"⚠️ NOTA DOBEL: nota dari {name} ini sama persis dengan nota PO {lama['ID']} ({status}). "
                     "Jangan dibayar dua kali. Tidak dikaitkan ke PO lain.")
            for to in self._finance_targets():
                self.wa.send_media(to, media["kind"], media["id"], pesan, media.get("filename", ""))
            if self.s.owner_number not in self._finance_targets():
                self.notify_internal(self.s.owner_number, pesan)
            return f"Nota ini sudah pernah kami terima untuk PO {lama['ID']}, jadi tidak dicatat ulang. Terima kasih."
        cands = self._unpaid(name)
        peringatan: list[str] = []
        if cands:
            d = cands[-1]
            baca = self.reader.read(data, media.get("mime") or "") if self.reader else None
            if self.reader:
                peringatan = cek_nota(d["Total"], baca, self._nota_lama(name, d["ID"]))
            simpan = {**media, "waktu": stamp, "sidik": sidik}
            if baca:
                simpan.update({k: baca.get(k) for k in ("total", "rek_fp", "rek_last4", "rekening_bank")})
            simpan["peringatan"] = peringatan
            self.sheets.ubah_draf(d["ID"], Nota=json.dumps(simpan, ensure_ascii=False))
            info = f"PO {d['ID']} ({d['Proyek']}), total PO {_rp(d['Total'])}"
            if baca and not peringatan:
                info += ", total nota cocok"
            if len(cands) > 1:
                info += ". PO lain yang belum dibayar untuk supplier ini: " + ", ".join(x["ID"] for x in cands[:-1])
        else:
            info = "TIDAK ADA PO yang disetujui dan belum dibayar untuk supplier ini, mohon dicek Arif"
        cek = ("\n" + "\n".join(peringatan)) if peringatan else ""
        caption = (f"Nota dari {name}. {info}. {msg.get('text') or ''}".strip() + cek +
                   "\nSetelah dibayar, kirim foto bukti transfer ke nomor ini.")
        for to in self._finance_targets():
            self.wa.send_media(to, media["kind"], media["id"], caption, media.get("filename", ""))
        if self.s.owner_number not in self._finance_targets():
            self.notify_internal(self.s.owner_number,
                                 f"Nota dari {name} masuk dan sudah diteruskan ke keuangan. {info}.{cek}")
        return "Terima kasih, nota sudah kami terima dan diteruskan ke bagian keuangan."

    def gambar_penawaran(self, name: str, msg: dict) -> str:
        """Foto/PDF dari supplier saat belum ada PO disetujui (mis. daftar harga): teruskan ke Arif saja."""
        media = self._copy_media(msg["media"])
        self.wa.send_media(self.s.owner_number, media["kind"], media["id"],
                           f"Kiriman dari supplier {name} (belum ada PO disetujui, mungkin penawaran harga). "
                           f"{msg.get('text') or ''}".strip(), media.get("filename", ""))
        return "Terima kasih, sudah kami terima dan teruskan ke pimpinan."

    # ------------------------------------------------------------------ 2. bukti transfer dari keuangan
    def bukti_dari_finance(self, number: str, msg: dict, now: datetime) -> str | None:
        """Simpan bukti, lalu minta keuangan memilih PO. Kembalikan teks balasan (None = sudah dibalas tombol)."""
        media, data = self._copy_media(msg["media"], with_data=True)
        media["sidik"] = sidik_file(data)
        lama = self._sudah_dipakai("Bukti", media["sidik"])
        if lama:
            name = self.s.finance.get(number) or ("Arif" if number == self.s.owner_number else number)
            pesan = (f"⚠️ BUKTI DOBEL: bukti transfer dari {name} sama persis dengan bukti PO {lama['ID']} "
                     f"({lama['Vendor']}, {_rp(lama['Total'])}) yang sudah tercatat dibayar. Tidak dipakai lagi.")
            if number != self.s.owner_number:
                self.notify_internal(self.s.owner_number, pesan)
            return pesan + " Kalau ini pembayaran lain, kirim foto bukti transfer yang baru."
        self.store.put(f"bukti:{number}", json.dumps(media))
        m = ID_RE.search(msg.get("text") or "")
        if m:
            return self.tandai_lunas(number, m.group(1).upper(), now)
        unpaid = self._unpaid()
        if not unpaid:
            return "Bukti diterima, tapi tidak ada PO disetujui yang belum dibayar. Tulis ID PO di keterangan foto, atau hubungi Arif."
        with_nota = [d for d in unpaid if d.get("Nota")] or unpaid
        top = with_nota[-3:]
        body = "Bukti transfer ini untuk PO yang mana?\n" + "\n".join(
            f"- {d['ID']}: {d['Vendor']}, {_rp(d['Total'])}" for d in top)
        if len(unpaid) > len(top):
            body += "\nKalau tidak ada di tombol, balas: bayar <ID PO>"
        self.wa.send_buttons(number, body, [(f"bayar:{d['ID']}", d["ID"][-20:]) for d in top])
        return None

    # ------------------------------------------------------------------ 3. tandai lunas + kirim ke supplier
    def tandai_lunas(self, number: str, draf_id: str, now: datetime) -> str:
        if number not in self.s.finance and number != self.s.owner_number:
            return "Hanya bagian keuangan atau Arif yang bisa menandai PO sudah dibayar."
        raw = self.store.get(f"bukti:{number}")
        if not raw:
            return "Bukti transfer belum ada atau sudah lebih dari 24 jam. Kirim ulang foto bukti transfernya."
        d = self.sheets.ambil_draf(draf_id)
        if not d:
            return f"PO {draf_id} tidak ditemukan."
        if d.get("Dibayar"):
            return f"⚠️ PO {draf_id} sudah tercatat dibayar ({d['Dibayar']}). Jangan dibayar dua kali."
        if d["Status"] != APPROVED:
            return f"PO {draf_id} tidak menunggu pembayaran (status: {d['Status']})."
        media = json.loads(raw)
        stamp = now.strftime("%d-%m-%y %H:%M")
        name = self.s.finance.get(number) or ("Arif" if number == self.s.owner_number else number)
        terkirim = self._kirim_bukti(d, media)
        selesai = diterima_ok(d)
        self.sheets.update_status_po(d["File ID"], int(float(d["No PO"])), REKAP_DONE if selesai else REKAP_PAID,
                                     f"Dibayar ({name}) {stamp}" + ("" if terkirim else "; bukti belum terkirim ke supplier"))
        fields = {"Dibayar": f"{stamp} oleh {name}", "Bukti": media.get("sidik", "")}
        if selesai:
            fields["Status"] = DONE
        self.sheets.ubah_draf(draf_id, **fields)
        self.store.put(f"bukti:{number}", "")
        status = "*Sudah Selesai* (barang sudah diterima)" if selesai else "*Sudah dibayar* (menunggu barang diterima)"
        hasil = (f"✅ PO {draf_id} ({d['Vendor']}, {_rp(d['Total'])}) ditandai {status}. "
                 + ("Bukti transfer sudah dikirim ke supplier." if terkirim else
                    "Bukti transfer BELUM terkirim ke supplier (supplier tidak aktif chat dalam 24 jam terakhir), "
                    "mohon kirim manual."))
        if number != self.s.owner_number:
            self.notify_internal(self.s.owner_number, f"{name}: {hasil}")
        return hasil

    # ------------------------------------------------------------------ 4. barang diterima
    def _belum_diterima(self) -> list[dict]:
        return [d for d in self.sheets.daftar_draf(APPROVED) if not diterima_ok(d)]

    def minta_pilih_terima(self, number: str) -> str | None:
        rows = self._belum_diterima()
        if not rows:
            return "Tidak ada PO disetujui yang menunggu barang datang."
        top = rows[-3:]
        body = "Barang dari PO mana yang sudah diterima?\n" + "\n".join(
            f"- {d['ID']}: {d['Vendor']}, {d['Proyek']}" for d in top)
        if len(rows) > len(top):
            body += "\nKalau tidak ada di tombol, balas: terima <ID PO>"
        self.wa.send_buttons(number, body, [(f"terima:{d['ID']}", d["ID"][-20:]) for d in top])
        return None

    def tanya_kondisi(self, number: str, draf_id: str) -> str | None:
        d = self.sheets.ambil_draf(draf_id)
        if not d or d["Status"] != APPROVED or diterima_ok(d):
            return f"PO {draf_id} tidak menunggu barang datang."
        try:
            items = json.loads(d.get("Rincian") or "[]")
        except ValueError:
            items = []
        rinci = "\n".join(f"- {i.get('uraian')} {i.get('volume', '')} {i.get('satuan', '')}" for i in items[:8])
        self.wa.send_buttons(number, f"PO {draf_id} dari {d['Vendor']}:\n{rinci}\n\nBagaimana barangnya?",
                             [(f"trm_ok:{draf_id}", "Sesuai"), (f"trm_kurang:{draf_id}", "Kurang"),
                              (f"trm_rusak:{draf_id}", "Rusak")])
        return None

    def tandai_diterima(self, number: str, draf_id: str, now: datetime, kondisi: str = "sesuai") -> str:
        if number not in getattr(self.s, "receivers", {}) and number != self.s.owner_number:
            return "Hanya penerima barang atau Arif yang bisa menandai barang diterima."
        d = self.sheets.ambil_draf(draf_id)
        if not d:
            return f"PO {draf_id} tidak ditemukan."
        if d["Status"] != APPROVED or diterima_ok(d):
            return f"PO {draf_id} tidak menunggu barang datang (status: {d['Status']})."
        stamp = now.strftime("%d-%m-%y %H:%M")
        name = self.s.receivers.get(number) or ("Arif" if number == self.s.owner_number else number)
        no = int(float(d["No PO"]))
        if not d.get("Diterima"):  # kedatangan pertama saja; penyelesaian masalah oleh Arif tidak dihitung ulang
            self._rekam(d, now, kondisi)
        if kondisi != "sesuai":
            self.sheets.update_status_po(d["File ID"], no, REKAP_PAID if d.get("Dibayar") else REKAP_PROCESS,
                                         f"Barang {kondisi} ({name}) {stamp}")
            self.sheets.ubah_draf(draf_id, Diterima=f"MASALAH {kondisi} {stamp} oleh {name}")
            self.store.put(f"catatan_terima:{number}", draf_id)
            pesan = (f"⚠️ Barang PO {draf_id} dari {d['Vendor']} diterima {name} dalam kondisi *{kondisi.upper()}*. "
                     "PO belum dianggap selesai.")
            self.notify_internal(self.s.owner_number, pesan + " Kalau sudah beres, balas: terima " + draf_id)
            if not d.get("Dibayar"):
                for f in self.s.finance:
                    self.notify_internal(f, pesan + " Mohon tahan pembayaran sampai ada keputusan Arif.")
            return (f"Dicatat: barang PO {draf_id} *{kondisi}*. Arif sudah dikabari. "
                    "Tolong balas dengan keterangan singkat (apa yang kurang/rusak dan berapa).")
        sudah_bayar = bool(d.get("Dibayar"))
        self.sheets.update_status_po(d["File ID"], no, REKAP_DONE if sudah_bayar else REKAP_PROCESS,
                                     f"Barang diterima sesuai ({name}) {stamp}")
        fields = {"Diterima": f"{stamp} oleh {name}"}
        if sudah_bayar:
            fields["Status"] = DONE
        self.sheets.ubah_draf(draf_id, **fields)
        hasil = (f"✅ Barang PO {draf_id} ({d['Vendor']}) dicatat sudah diterima sesuai. "
                 + ("Status *Sudah Selesai*." if sudah_bayar else "Menunggu pembayaran."))
        if number != self.s.owner_number:
            self.notify_internal(self.s.owner_number, f"{name}: {hasil}")
        if not sudah_bayar:
            for f in self.s.finance:
                self.notify_internal(f, f"Barang PO {draf_id} dari {d['Vendor']} ({_rp(d['Total'])}) sudah diterima {name}.")
        return hasil

    def _rekam(self, d: dict, now: datetime, kondisi: str) -> None:
        batas = batas_kirim(d.get("Janji kirim"))
        try:
            self.sheets.catat_rekam({
                "Tanggal": now.strftime("%Y-%m-%d %H:%M"), "PO": d["ID"], "Supplier": d["Vendor"],
                "Batas kirim": batas.strftime("%Y-%m-%d %H:%M") if batas else "",
                "Diterima": now.strftime("%Y-%m-%d %H:%M"),
                "Tepat waktu": ("ya" if now <= batas else "tidak") if batas else "-", "Kondisi": kondisi})
        except Exception:
            log.warning("Gagal mencatat rekam supplier %s", d.get("ID"), exc_info=True)

    def catatan_masalah(self, number: str, text: str, now: datetime) -> str | None:
        """Keterangan dari penerima setelah menandai kurang/rusak (berlaku 2 jam)."""
        draf_id = self.store.get(f"catatan_terima:{number}", max_age=7200)
        if not draf_id or not (text or "").strip():
            return None
        self.store.put(f"catatan_terima:{number}", "")
        d = self.sheets.ambil_draf(draf_id)
        if d:
            name = self.s.receivers.get(number) or number
            self.sheets.update_status_po(d["File ID"], int(float(d["No PO"])),
                                         REKAP_PAID if d.get("Dibayar") else REKAP_PROCESS, f"Ket. {name}: {text[:200]}")
            self.notify_internal(self.s.owner_number, f"Keterangan {name} untuk PO {draf_id}: {text[:500]}")
        return "Terima kasih, keterangan sudah diteruskan ke Arif."

    def _kirim_bukti(self, d: dict, media: dict) -> bool:
        num = self.s.supplier_number(d["Vendor"]) if hasattr(self.s, "supplier_number") else ""
        if not num or time.time() - self.store.last_user_ts(num) > WINDOW_SECONDS:
            return False
        try:
            self.wa.send_supplier_media(num, media["kind"], media["id"],
                                        f"Bukti transfer pembayaran PO {d['ID']} sebesar {_rp(d['Total'])}. Terima kasih.",
                                        media.get("filename", ""))
        except Exception:
            log.warning("Gagal kirim bukti ke %s", d["Vendor"], exc_info=True)
            return False
        self.store.add(num, "assistant", f"[bukti transfer PO {d['ID']}]")
        return True
