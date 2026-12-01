"""Alur nota dan pembayaran (permintaan Arif, 2026-12-01), sengaja TANPA AI:

1. Supplier mengirim nota (foto/PDF) ke bot -> bot meneruskannya ke bagian keuangan (Ica) dan Arif,
   ditautkan ke PO yang sudah disetujui untuk supplier itu.
2. Ica membayar sendiri (bot tidak pernah membayar), lalu mengirim bukti transfer (foto/PDF) ke bot.
3. Ica memilih PO lewat tombol (atau menulis ID PO di keterangan foto) -> bot mengirim bukti transfer ke supplier,
   status di Rekap Payment jadi "Sudah Selesai", dan Arif dikabari.

Hanya nomor keuangan dan Arif yang bisa menandai PO sudah dibayar.
"""
from __future__ import annotations

import json
import logging
import re
import time
from datetime import datetime

log = logging.getLogger(__name__)

APPROVED = "Disetujui"
DONE = "Selesai"
REKAP_DONE = "Sudah Selesai"
WINDOW_SECONDS = 23 * 3600
ID_RE = re.compile(r"\b([A-Za-z0-9]+-\d{6}-\d+)\b")


def _rp(n) -> str:
    try:
        return "Rp " + f"{round(float(n)):,}".replace(",", ".")
    except (TypeError, ValueError):
        return str(n or "-")


def parse_pay_button(button_id: str | None) -> str | None:
    if button_id and button_id.startswith("bayar:"):
        return button_id.partition(":")[2] or None
    return None


class Payments:
    def __init__(self, settings, sheets, wa, store, notify_internal):
        self.s, self.sheets, self.wa, self.store = settings, sheets, wa, store
        self.notify_internal = notify_internal

    # ------------------------------------------------------------------ helpers
    def _unpaid(self, vendor: str | None = None) -> list[dict]:
        rows = [d for d in self.sheets.daftar_draf(APPROVED) if not d.get("Dibayar")]
        if vendor:
            rows = [d for d in rows if d["Vendor"].strip().lower() == vendor.strip().lower()]
        return rows

    def _copy_media(self, media: dict) -> dict:
        """Unduh media dari Meta lalu unggah ulang supaya bisa diteruskan ke nomor lain."""
        data, mime = self.wa.download_media(media["id"])
        new_id = self.wa.upload_media(data, mime or media.get("mime", ""), media.get("filename") or "nota")
        return {"id": new_id, "kind": media["kind"], "mime": mime, "filename": media.get("filename", "")}

    def _finance_targets(self) -> list[str]:
        return list(self.s.finance) or [self.s.owner_number]

    # ------------------------------------------------------------------ 1. nota dari supplier
    def nota_dari_supplier(self, number: str, name: str, msg: dict, now: datetime) -> str:
        media = self._copy_media(msg["media"])
        stamp = now.strftime("%Y-%m-%d %H:%M")
        cands = self._unpaid(name)
        if cands:
            d = cands[-1]
            self.sheets.ubah_draf(d["ID"], Nota=json.dumps({**media, "waktu": stamp}, ensure_ascii=False))
            info = f"PO {d['ID']} ({d['Proyek']}), total PO {_rp(d['Total'])}"
            if len(cands) > 1:
                info += ". PO lain yang belum dibayar untuk supplier ini: " + ", ".join(x["ID"] for x in cands[:-1])
        else:
            info = "TIDAK ADA PO yang disetujui dan belum dibayar untuk supplier ini, mohon dicek Arif"
        caption = (f"Nota dari {name}. {info}. {msg.get('text') or ''}".strip() +
                   "\nSetelah dibayar, kirim foto bukti transfer ke nomor ini.")
        for to in self._finance_targets():
            self.wa.send_media(to, media["kind"], media["id"], caption, media.get("filename", ""))
        if self.s.owner_number not in self._finance_targets():
            self.notify_internal(self.s.owner_number, f"Nota dari {name} masuk dan sudah diteruskan ke keuangan. {info}.")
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
        media = self._copy_media(msg["media"])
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
        if d["Status"] != APPROVED or d.get("Dibayar"):
            return f"PO {draf_id} tidak menunggu pembayaran (status: {d['Status']})."
        media = json.loads(raw)
        stamp = now.strftime("%d-%m-%y %H:%M")
        name = self.s.finance.get(number) or ("Arif" if number == self.s.owner_number else number)
        terkirim = self._kirim_bukti(d, media)
        self.sheets.update_status_po(d["File ID"], int(float(d["No PO"])), REKAP_DONE,
                                     f"Dibayar ({name}) {stamp}" + ("" if terkirim else "; bukti belum terkirim ke supplier"))
        self.sheets.ubah_draf(draf_id, Status=DONE, Dibayar=f"{stamp} oleh {name}")
        self.store.put(f"bukti:{number}", "")
        hasil = (f"✅ PO {draf_id} ({d['Vendor']}, {_rp(d['Total'])}) ditandai *Sudah Selesai*. "
                 + ("Bukti transfer sudah dikirim ke supplier." if terkirim else
                    "Bukti transfer BELUM terkirim ke supplier (supplier tidak aktif chat dalam 24 jam terakhir), "
                    "mohon kirim manual."))
        if number != self.s.owner_number:
            self.notify_internal(self.s.owner_number, f"{name}: {hasil}")
        return hasil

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
