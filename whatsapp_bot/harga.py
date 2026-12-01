"""Cek harga PO terhadap Master Barang (aturan CLAUDE.md: peringatan bila harga naik > 10% dari pembelian terakhir).

Tanpa AI: barang dicocokkan bila semua kata nama barang di master ada di uraian PO dan satuannya sama.
"""
from __future__ import annotations

import re

NAIK_MAKS = 0.10


def angka_rp(v) -> float | None:
    """'Rp 250,000' / 'Rp 1.250.000' / 250000 -> 250000.0"""
    if isinstance(v, (int, float)):
        return float(v)
    teks = re.sub(r"[.,]\d{1,2}$", "", str(v or "").strip())  # buang sen di belakang
    digits = re.sub(r"\D", "", teks)
    return float(digits) if digits else None


def _rp(n) -> str:
    try:
        return "Rp " + f"{round(float(n)):,}".replace(",", ".")
    except (TypeError, ValueError):
        return str(n or "-")


def _kata(text: str) -> set[str]:
    return set(re.findall(r"\w+", (text or "").lower()))


def cocokkan(uraian: str, satuan: str, master: list[dict]) -> dict | None:
    """Baris master yang paling cocok dengan uraian, atau None."""
    kata = _kata(uraian)
    best, best_n = None, 0
    for r in master:
        nama = _kata(str(r.get("Nama Barang", "")))
        if not nama or not nama <= kata:
            continue
        sat_m = str(r.get("Satuan", "")).strip().lower()
        if satuan and sat_m and satuan.strip().lower() != sat_m:
            continue
        if len(nama) > best_n:
            best, best_n = r, len(nama)
    return best


def cek_harga(items: list[dict], master: list[dict]) -> tuple[list[str], list[dict]]:
    """Kembalikan (peringatan, cocok). cocok = [{kode, uraian, harga}] untuk memperbarui master setelah disetujui."""
    peringatan, cocok = [], []
    for it in items:
        if str(it.get("uraian", "")).strip().lower() == "ongkos kirim":
            continue
        r = cocokkan(str(it.get("uraian", "")), str(it.get("satuan", "")), master)
        if not r:
            continue
        try:
            harga = float(it.get("harga") or 0)
        except (TypeError, ValueError):
            continue
        cocok.append({"kode": r.get("Kode"), "uraian": it.get("uraian"), "harga": harga})
        lama = angka_rp(r.get("Harga terakhir"))
        if lama and harga > lama * (1 + NAIK_MAKS):
            naik = (harga - lama) / lama * 100
            peringatan.append(f"⚠️ HARGA NAIK {naik:.0f}%: {it.get('uraian')} {_rp(harga)}, terakhir {_rp(lama)} "
                              f"di {r.get('Supplier terakhir') or '?'} ({r.get('Tanggal terakhir') or '?'})")
    return peringatan, cocok
