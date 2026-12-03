"""Aturan jam pengiriman (keputusan Arif, 2026-12-01).

Barang harus sampai di lokasi sebelum jam 17.00, kecuali ada permintaan khusus kirim malam (lembur).
Tanggal kirim ditulis "YYYY-MM-DD" (artinya sebelum 17.00) atau "YYYY-MM-DD HH:MM" (jam khusus, mis. lembur malam).
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta

JAM_BATAS = 17  # barang wajib sampai sebelum jam ini

_TGL = re.compile(r"(\d{4}-\d{2}-\d{2})(?:[ T](\d{1,2})[:.](\d{2}))?")


def batas_kirim(text: str | None) -> datetime | None:
    """Batas waktu barang harus sampai. Tanpa jam = hari itu jam 17.00."""
    m = _TGL.search(text or "")
    if not m:
        return None
    try:
        tgl = datetime.strptime(m.group(1), "%Y-%m-%d")
    except ValueError:
        return None
    if m.group(2):
        return tgl + timedelta(hours=int(m.group(2)), minutes=int(m.group(3)))
    return tgl + timedelta(hours=JAM_BATAS)


def ada_jam_khusus(text: str | None) -> bool:
    m = _TGL.search(text or "")
    return bool(m and m.group(2))


def keterangan_kirim(tanggal: str) -> str:
    """Teks tanggal butuh untuk supplier, dengan aturan jam kirim."""
    tanggal = (tanggal or "").strip()
    if not tanggal:
        return f"sampai lokasi sebelum jam {JAM_BATAS}.00"
    if ada_jam_khusus(tanggal):
        return f"{tanggal} (permintaan khusus kirim di jam ini, lembur)"
    return f"{tanggal}, sampai lokasi sebelum jam {JAM_BATAS}.00"
