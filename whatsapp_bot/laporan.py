"""Laporan pembelian bulanan (tanpa AI), ditulis ke tab "Laporan YYYY-MM" di spreadsheet master.

Sumber: file PO resmi tiap proyek di Google Drive (tab Rekap Payment + tab per-PO bernomor + tab detail bulanan).
Isinya: belanja per proyek, per supplier (nama baku), dan per barang. Tidak membuat file Drive baru, dan tidak
mengubah file PO.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import date, datetime

from .harga import angka_rp
from .sheets import MONTHS, _cell, header_map

log = logging.getLogger(__name__)

BATAL = ("batal", "tolak")
LUNAS = ("dibayar", "selesai")


@dataclass
class PO:
    no: int
    tanggal: str
    vendor: str
    total: float
    status: str
    items: list[dict] = field(default_factory=list)


def _rp(n) -> str:
    try:
        return "Rp " + f"{round(float(n)):,}".replace(",", ".")
    except (TypeError, ValueError):
        return str(n or "-")


def _num(v) -> float:
    if v is None or str(v).strip() == "":
        return 0.0
    try:
        return float(str(v).replace(",", "."))
    except ValueError:
        return angka_rp(v) or 0.0


def _no(text: str) -> int | None:
    t = str(text or "").strip()
    return int(float(t)) if re.fullmatch(r"\d+(\.0+)?", t) else None


def _items_rows(values: list[list[str]], grouped: bool) -> dict[int | None, list[dict]]:
    """Baris barang dari tab detail. grouped=True untuk tab bulanan (kolom NO = nomor PO di baris pertama grup)."""
    if not values:
        return {}
    hm = header_map(values[0])
    if "uraian" not in hm:
        return {}
    out: dict[int | None, list[dict]] = {}
    cur: int | None = None
    for r in range(1, len(values)):
        no = _cell(values, r, hm.get("no", 0))
        if no.upper().startswith("TOTAL"):
            break
        uraian = _cell(values, r, hm["uraian"])
        if grouped and _no(no) is not None:
            cur = _no(no)
        if not uraian:
            continue
        it = {
            "uraian": uraian,
            "satuan": _cell(values, r, hm["satuan"]) if "satuan" in hm else "",
            "volume": _num(_cell(values, r, hm["volume"])) if "volume" in hm else 0.0,
            "harga": angka_rp(_cell(values, r, hm["harga"])) if "harga" in hm else None,
            "total": angka_rp(_cell(values, r, hm["total"])) if "total" in hm else None,
        }
        # Harga borongan (satu angka untuk beberapa barang) bukan harga satuan: jangan dipakai untuk min/maks.
        h, v, t = it["harga"], it["volume"], it["total"]
        if h and v and t and abs(h * v - t) > max(1.0, 0.01 * t):
            it["harga"] = None
        out.setdefault(cur if grouped else None, []).append(it)
    return out


def parse_file_po(rekap: list[list[str]], tabs: dict[str, list[list[str]]]) -> list[PO]:
    """Gabungkan Rekap Payment dengan detail barang. Tab per-PO (judul = nomor PO) diutamakan dari tab bulanan."""
    if not rekap:
        return []
    hm = header_map(rekap[0])
    if any(k not in hm for k in ("no", "vendor", "total")):
        raise ValueError("kolom No / Nama Vendor / Total tidak ditemukan di Rekap Payment")
    pos: dict[int, PO] = {}
    for r in range(1, len(rekap)):
        no = _no(_cell(rekap, r, hm["no"]))
        vendor = _cell(rekap, r, hm["vendor"])
        if no is None or not vendor:
            continue
        pos[no] = PO(no=no, tanggal=_cell(rekap, r, hm["tanggal"]) if "tanggal" in hm else "", vendor=vendor,
                     total=angka_rp(_cell(rekap, r, hm["total"])) or 0.0,
                     status=_cell(rekap, r, hm["status"]) if "status" in hm else "")
    bulanan: dict[int | None, list[dict]] = {}
    for title, values in tabs.items():
        t = title.strip()
        if _no(t) is not None:
            if _no(t) in pos:
                pos[_no(t)].items = _items_rows(values, grouped=False).get(None, [])
        elif not t.lower().startswith(("rekap", "catatan", "template")):
            for k, v in _items_rows(values, grouped=True).items():
                bulanan.setdefault(k, []).extend(v)
    for no, po in pos.items():
        if not po.items and no in bulanan:
            po.items = bulanan[no]
    return sorted(pos.values(), key=lambda p: p.no)


def alias_supplier(rows: list[dict]) -> dict[str, str]:
    """Ejaan di file PO (huruf kecil) -> nama supplier baku, dari tab Supplier master."""
    out: dict[str, str] = {}
    for r in rows:
        baku = str(r.get("Nama Supplier", "")).strip()
        if not baku:
            continue
        out[baku.lower()] = baku
        for a in re.split(r"[;\n]+", str(r.get("Nama lain di file PO", ""))):
            if a.strip():
                out[a.strip().lower()] = baku
    return out


def nama_baku(vendor: str, alias: dict[str, str]) -> str:
    v = vendor.strip()
    for cand in (v, re.sub(r"\s*\(.*?\)\s*", " ", v).strip()):
        if cand.lower() in alias:
            return alias[cand.lower()]
    return v


def _kunci_barang(uraian: str) -> str:
    return re.sub(r"\s+", " ", uraian.strip().lower())


def susun(per_proyek_po: dict[str, list[PO]], alias: dict[str, str]) -> dict:
    proyek, supplier, barang = [], {}, {}
    for nama_proyek, pos in per_proyek_po.items():
        aktif = [p for p in pos if not any(b in p.status.lower() for b in BATAL)]
        lunas = sum(p.total for p in aktif if any(x in p.status.lower() for x in LUNAS))
        total = sum(p.total for p in aktif)
        proyek.append({"Proyek": nama_proyek, "Jumlah PO": len(aktif), "Total": total,
                       "Sudah dibayar/selesai": lunas, "Belum dibayar": total - lunas})
        for p in aktif:
            nama = nama_baku(p.vendor, alias)
            s = supplier.setdefault(nama, {"Supplier": nama, "Jumlah PO": 0, "Total": 0.0, "Proyek": set()})
            s["Jumlah PO"] += 1
            s["Total"] += p.total
            s["Proyek"].add(nama_proyek)
            for it in p.items:
                k = (_kunci_barang(it["uraian"]), (it.get("satuan") or "").strip().lower())
                b = barang.setdefault(k, {"Barang": it["uraian"].strip(), "Satuan": (it.get("satuan") or "").strip(),
                                          "Volume": 0.0, "Total": 0.0, "Harga terendah": None,
                                          "Harga tertinggi": None, "Supplier": set(), "PO": set()})
                b["Volume"] += it.get("volume") or 0
                total_it = it.get("total") or ((it.get("harga") or 0) * (it.get("volume") or 0))
                b["Total"] += total_it or 0
                h = it.get("harga")
                if h:
                    b["Harga terendah"] = h if b["Harga terendah"] is None else min(b["Harga terendah"], h)
                    b["Harga tertinggi"] = h if b["Harga tertinggi"] is None else max(b["Harga tertinggi"], h)
                b["Supplier"].add(nama)
                b["PO"].add((nama_proyek, p.no))
    sup = sorted(supplier.values(), key=lambda s: -s["Total"])
    for s in sup:
        s["Proyek"] = "; ".join(sorted(s["Proyek"]))
    bar = sorted(barang.values(), key=lambda b: -b["Total"])
    for b in bar:
        b["Supplier"] = "; ".join(sorted(b["Supplier"]))
        b["Jumlah PO"] = len(b.pop("PO"))
    return {"proyek": proyek, "supplier": sup, "barang": bar}


PROYEK_KOL = ["Proyek", "Jumlah PO", "Total", "Sudah dibayar/selesai", "Belum dibayar"]
SUPPLIER_KOL = ["Supplier", "Jumlah PO", "Total", "Proyek"]
BARANG_KOL = ["Barang", "Satuan", "Volume", "Total", "Harga terendah", "Harga tertinggi", "Supplier", "Jumlah PO"]


def baris_laporan(hasil: dict, judul: str, catatan: list[str]) -> list[list]:
    def blok(nama, kol, rows):
        out = [[nama], kol]
        out += [[("" if r.get(k) is None else r.get(k)) for k in kol] for r in rows]
        return out + [[]]

    total = sum(p["Total"] for p in hasil["proyek"])
    rows = [[judul], [f"Total belanja: {_rp(total)}"], *[[c] for c in catatan], []]
    rows += blok("PER PROYEK", PROYEK_KOL, hasil["proyek"])
    rows += blok("PER SUPPLIER", SUPPLIER_KOL, hasil["supplier"])
    rows += blok("PER BARANG (dari detail PO; baris tanpa harga dihitung volumenya saja)", BARANG_KOL, hasil["barang"])
    return rows


def ringkasan(hasil: dict, bulan: str) -> str:
    total = sum(p["Total"] for p in hasil["proyek"])
    lines = [f"📊 *Laporan pembelian {bulan}*", f"Total: *{_rp(total)}*"]
    for p in hasil["proyek"]:
        lines.append(f"- {p['Proyek']}: {_rp(p['Total'])} ({p['Jumlah PO']} PO, belum dibayar {_rp(p['Belum dibayar'])})")
    if hasil["supplier"]:
        lines.append("Supplier terbesar: " + ", ".join(f"{s['Supplier']} {_rp(s['Total'])}" for s in hasil["supplier"][:3]))
    if hasil["barang"]:
        lines.append("Barang terbesar: " + ", ".join(f"{b['Barang']} {_rp(b['Total'])}" for b in hasil["barang"][:3]))
    return "\n".join(lines)


def nama_bulan(tahun: int, bulan: int) -> str:
    return f"{MONTHS[bulan][0].title()} {tahun}"


class Laporan:
    def __init__(self, settings, sheets):
        self.s, self.sheets = settings, sheets

    def _baca_proyek(self, project, tahun: int, bulan: int) -> list[PO] | None:
        f = self.sheets.po_file(project, date(tahun, bulan, 1))
        if not f:
            return None
        sh = self.sheets.gc.open_by_key(f["id"])
        titles = [w.title for w in sh.worksheets()]
        rekap_t = next((t for t in titles if t.strip().lower().startswith("rekap")), None)
        if not rekap_t:
            return None
        res = sh.values_batch_get([f"'{t}'" for t in titles]).get("valueRanges", [])
        data = {t: (vr.get("values") or []) for t, vr in zip(titles, res)}
        return parse_file_po(data.pop(rekap_t), data)

    def buat(self, tahun: int, bulan: int, now: datetime) -> tuple[str, str]:
        """Tulis tab laporan. Kembalikan (ringkasan WA, link)."""
        per_proyek, catatan = {}, []
        for p in self.s.projects:
            try:
                pos = self._baca_proyek(p, tahun, bulan)
            except Exception:
                log.warning("Gagal membaca file PO %s", p.nama, exc_info=True)
                catatan.append(f"Gagal membaca file PO {p.nama}.")
                continue
            if pos is None:
                catatan.append(f"File PO {nama_bulan(tahun, bulan)} untuk {p.nama} belum ada.")
                continue
            per_proyek[p.nama] = pos
        hasil = susun(per_proyek, alias_supplier(self.sheets._records("Supplier")))
        judul = f"Laporan pembelian {nama_bulan(tahun, bulan)}"
        catatan.insert(0, f"Dibuat otomatis oleh bot {now:%Y-%m-%d %H:%M}. Sumber: file PO di folder P.O tiap proyek. "
                          "PO berstatus batal/ditolak tidak dihitung.")
        rows = baris_laporan(hasil, judul, catatan)
        tab = f"Laporan {tahun}-{bulan:02d}"
        try:
            ws = self.sheets.master.worksheet(tab)
            ws.clear()
        except Exception:
            ws = self.sheets.master.add_worksheet(title=tab, rows=max(200, len(rows) + 20), cols=10)
        width = max(len(r) for r in rows)
        rows = [r + [""] * (width - len(r)) for r in rows]
        ws.update(range_name="A1", values=rows, value_input_option="RAW")
        try:
            ws.format("B:H", {"numberFormat": {"type": "NUMBER", "pattern": "#,##0"}})
        except Exception:
            log.warning("Format angka laporan gagal", exc_info=True)
        link = f"https://docs.google.com/spreadsheets/d/{self.s.master_sheet_id}/edit#gid={ws.id}"
        return ringkasan(hasil, nama_bulan(tahun, bulan)) + f"\nDetail: {link}", link
