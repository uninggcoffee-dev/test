"""Persetujuan PO oleh pemilik. Logika ini sengaja TIDAK lewat AI: hanya tombol/teks dari nomor pemilik yang bisa
menyetujui atau menolak, sehingga pesan lain (termasuk yang mencoba menipu agent) tidak bisa menyetujui PO.
Pesanan final ke supplier hanya dikirim dari sini, setelah Arif menekan Setuju."""
from __future__ import annotations

import json
import logging
import re
import urllib.parse
from datetime import datetime

from .sheets import PENDING

log = logging.getLogger(__name__)

DECISION_RE = re.compile(r"^\s*(setuju|ok pesan|tolak|batal)\s+([A-Za-z0-9]+-\d{6}-\d+)\s*$", re.I)


def parse_decision(button_id: str | None, text: str) -> tuple[bool, str] | None:
    """('ok:ID' / 'no:ID' dari tombol) atau teks 'setuju ID' / 'tolak ID' -> (setuju?, ID)."""
    if button_id and ":" in button_id:
        kind, _, did = button_id.partition(":")
        if kind in ("ok", "no") and did:
            return kind == "ok", did
    m = DECISION_RE.match(text or "")
    if m:
        return m.group(1).lower() in ("setuju", "ok pesan"), m.group(2).upper()
    return None


def _rp(n) -> str:
    try:
        return "Rp " + f"{round(float(n)):,}".replace(",", ".")
    except (TypeError, ValueError):
        return str(n)


def approval_body(d: dict) -> str:
    try:
        items = json.loads(d.get("Rincian") or "[]")
    except json.JSONDecodeError:
        items = []
    lines = [f"- {i['uraian']} {i.get('volume', '')} {i.get('satuan', '')} x {_rp(i.get('harga', 0))}" for i in items[:8]]
    if len(items) > 8:
        lines.append(f"- ...dan {len(items) - 8} baris lain")
    return (f"*PERSETUJUAN PO {d['ID']}*\n"
            f"Proyek: {d['Proyek']}\nSupplier: {d['Vendor']}\n" + "\n".join(lines) +
            f"\n*Total: {_rp(d['Total'])}*\n" + (f"{d['Peringatan harga']}\n" if d.get("Peringatan harga") else "") +
            f"Pembanding: {d.get('Pembanding') or '-'}\n"
            f"Diminta: {d.get('Peminta') or '-'}\nFile: {d.get('File PO')} no {d.get('No PO')}")


def wa_link(number: str, text: str) -> str:
    digits = re.sub(r"\D", "", number or "")
    if digits.startswith("0"):
        digits = "62" + digits[1:]
    if not digits:
        return ""
    return f"https://wa.me/{digits}?text={urllib.parse.quote(text)}"


class Approvals:
    def __init__(self, settings, sheets, wa, store=None):
        self.s, self.sheets, self.wa, self.store = settings, sheets, wa, store

    def _kirim_ke_supplier(self, vendor: str, pesan: str) -> bool:
        """Kirim pesanan final ke supplier terdaftar. Hanya dipanggil dari decide() setelah Arif setuju.
        Hanya bila supplier membalas dalam 23 jam terakhir (jendela layanan WA); kalau tidak, Arif kirim manual."""
        import time
        num = self.s.supplier_number(vendor) if hasattr(self.s, "supplier_number") else ""
        if not num or not pesan or self.store is None:
            return False
        if time.time() - self.store.last_user_ts(num) > 23 * 3600:
            return False
        try:
            self.wa.send_supplier_text(num, pesan)
        except Exception:
            return False
        self.store.add(num, "assistant", pesan)
        return True

    def notify(self, d: dict) -> str:
        """Kirim permintaan persetujuan ke pemilik. Kembalikan keterangan untuk agent."""
        from .wa import REENGAGEMENT_ERROR, WhatsAppError
        try:
            self.wa.send_buttons(self.s.owner_number, approval_body(d),
                                 [(f"ok:{d['ID']}", "Setuju"), (f"no:{d['ID']}", "Tolak")])
        except WhatsAppError as e:
            if e.code != REENGAGEMENT_ERROR:
                raise
            if not self.s.approval_template:
                return ("Arif belum mengirim pesan ke nomor agent dalam 24 jam terakhir, jadi notifikasi tertunda. "
                        "Permintaan persetujuan akan dikirim otomatis begitu Arif mengirim pesan apa saja.")
            self.wa.send_template(self.s.owner_number, self.s.approval_template, self.s.template_lang,
                                  [d["ID"], d["Vendor"], _rp(d["Total"])])
        self.sheets.ubah_draf(d["ID"], **{"Notif terkirim": "ya"})
        return "Permintaan persetujuan sudah dikirim ke Arif."

    def flush_pending(self) -> None:
        """Dipanggil saat pemilik mengirim pesan: kirim ulang permintaan yang tertunda."""
        for d in self.sheets.daftar_draf(PENDING):
            if d.get("Notif terkirim") != "ya":
                self.notify(d)

    def _perbarui_master(self, d: dict, now: datetime) -> None:
        """Harga yang disetujui jadi 'Harga terakhir' di Master Barang. Gagal di sini tidak membatalkan persetujuan."""
        if not d.get("Harga master") or not hasattr(self.sheets, "perbarui_harga_barang"):
            return
        try:
            self.sheets.perbarui_harga_barang(json.loads(d["Harga master"]), d["Vendor"], d.get("Proyek", ""),
                                              now.strftime("%Y-%m-%d"))
        except Exception:
            log.warning("Gagal memperbarui Master Barang untuk %s", d.get("ID"), exc_info=True)

    def decide(self, draf_id: str, approve: bool, now: datetime, oleh: str = "Arif") -> str:
        d = self.sheets.ambil_draf(draf_id)
        if not d:
            return f"PO {draf_id} tidak ditemukan."
        if d["Status"] != PENDING:
            return f"PO {draf_id} sudah diputuskan sebelumnya: {d['Status']}."
        stamp = now.strftime("%d-%m-%y %H:%M")
        no = int(float(d["No PO"]))
        if approve:
            self.sheets.update_status_po(d["File ID"], no, "Sedang Proses", f"Disetujui {oleh} {stamp}")
            self.sheets.ubah_draf(draf_id, Status="Disetujui", Diputuskan=f"{stamp} {oleh}")
            self._perbarui_master(d, now)
            pesan = d.get("Draf pesan supplier") or ""
            if self._kirim_ke_supplier(d["Vendor"], pesan):
                reply = (f"✅ PO {draf_id} disetujui, status di file PO jadi *Sedang Proses*, dan pesanan sudah "
                         f"dikirim bot ke {d['Vendor']}:\n\n{pesan}")
            else:
                nomor = self.s.supplier_number(d["Vendor"]) if hasattr(self.s, "supplier_number") else ""
                link = wa_link(nomor or self.sheets.kontak_supplier(d["Vendor"]), pesan)
                reply = (f"✅ PO {draf_id} disetujui dan status di file PO jadi *Sedang Proses*.\n\n"
                         f"Silakan kirim pesan ini ke {d['Vendor']}:\n\n{pesan}")
                reply += f"\n\nKetuk untuk membuka chat supplier dengan pesan siap kirim:\n{link}" if link else \
                    "\n\n(Kontak WA supplier belum ada di spreadsheet master, jadi salin pesannya manual.)"
            peminta_msg = f"PO {draf_id} untuk {d['Vendor']} sudah disetujui{'' if oleh == 'Arif' else ' (' + oleh + ')'} dan sedang dipesan."
        else:
            self.sheets.update_status_po(d["File ID"], no, "Dibatalkan", f"Ditolak Arif {stamp}")
            self.sheets.ubah_draf(draf_id, Status="Ditolak", Diputuskan=stamp)
            reply = f"❌ PO {draf_id} ditolak. Status di file PO jadi *Dibatalkan*."
            peminta_msg = f"PO {draf_id} untuk {d['Vendor']} tidak disetujui Arif. Hubungi Arif untuk detailnya."
        peminta = d.get("Nomor peminta", "")
        if peminta and peminta != self.s.owner_number and peminta in self.s.allowed_numbers:
            try:
                self.wa.send_text(peminta, peminta_msg)
            except Exception:
                pass  # di luar jendela 24 jam; peminta bisa cek dengan bertanya status PO
        return reply
