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
from .sheets import MONTHS, XLSX_MIME, _cell, header_map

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


_KATA_CATATAN = re.compile(r"\b(isi|pcs|unit|paket|before|deliv|retur|lunas)\b", re.I)


def _catatan(text: str) -> bool:
    """KETERANGAN yang berupa catatan (mis. "isi 5 unit", "before deliv"), bukan nama vendor."""
    t = re.sub(r"\(.*?\)", " ", text).strip()  # "Toko X (2 unit)" tetap nama vendor
    return not t or bool(re.match(r"^\d", t) or _KATA_CATATAN.search(t))


def _items_rows(values: list[list[str]], grouped: bool) -> dict[int | None, list[dict]]:
    """Baris barang dari tab detail. grouped=True untuk tab bulanan (kolom NO = nomor PO di baris pertama grup)."""
    if not values:
        return {}
    hm = header_map(values[0])
    if "uraian" not in hm:
        return {}
    out: dict[int | None, list[dict]] = {}
    cur: int | None = None
    c_ven = hm.get("vendor", hm.get("keterangan"))
    vendor, tgl_grup = "", None
    for r in range(1, len(values)):
        no = _cell(values, r, hm.get("no", 0))
        if no.upper().startswith("TOTAL"):
            break
        uraian = _cell(values, r, hm["uraian"])
        if grouped and _no(no) is not None:
            cur, vendor = _no(no), ""
            tgl_grup = _ddmmyy(_cell(values, r, hm["tanggal"])) if "tanggal" in hm else None
        if not uraian:
            vendor = ""  # baris kosong memisahkan kelompok vendor
            continue
        ket = _cell(values, r, c_ven) if c_ven is not None else ""
        if ket and not _catatan(ket):
            vendor = ket  # vendor berlaku untuk baris di bawahnya sampai diganti
        it = {
            "vendor": vendor,
            "tgl": tgl_grup if grouped else None,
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


def _ddmmyy(text: str) -> str | None:
    """'02-10-26' / '1/11/26' / '021026' -> '021026'."""
    t = str(text or "").strip()
    if re.fullmatch(r"\d{6}", t):
        d, m = int(t[:2]), int(t[2:4])
        return t if 1 <= d <= 31 and 1 <= m <= 12 else None
    parts = re.split(r"[-/.]", t)
    if len(parts) == 3 and all(x.isdigit() for x in parts):
        return f"{int(parts[0]):02d}{int(parts[1]):02d}{int(parts[2]) % 100:02d}"
    return None


def parse_file_po(rekap: list[list[str]], tabs: dict[str, list[list[str]]]) -> list[PO]:
    """Gabungkan Rekap Payment dengan detail barang.

    Format yang didukung:
    - tab per-PO (judul = nomor PO), diutamakan;
    - tab per-tanggal (judul ddmmyy, format lama) untuk baris Rekap bertanggal sama;
    - tab detail bulanan (kolom NO = nomor PO di baris pertama tiap grup).
    Kolom Nama Vendor di Rekap boleh kosong; vendor lalu diambil dari kolom KETERANGAN di detail barang.
    """
    if not rekap:
        return []
    hm = header_map(rekap[0])
    if any(k not in hm for k in ("no", "total")):
        raise ValueError("kolom No / Total tidak ditemukan di Rekap Payment")
    pos: list[PO] = []
    for r in range(1, len(rekap)):
        no = _no(_cell(rekap, r, hm["no"]))
        vendor = _cell(rekap, r, hm["vendor"]) if "vendor" in hm else ""
        tanggal = _cell(rekap, r, hm["tanggal"]) if "tanggal" in hm else ""
        total = angka_rp(_cell(rekap, r, hm["total"])) or 0.0
        if no is None or not (vendor or tanggal) or not total:
            continue  # baris nomor kosong yang disiapkan untuk PO berikutnya
        pos.append(PO(no=no, tanggal=tanggal, vendor=vendor, total=total,
                      status=_cell(rekap, r, hm["status"]) if "status" in hm else ""))

    def pertama_tanpa_barang(cocok) -> PO | None:
        return next((p for p in pos if cocok(p) and not p.items), None)

    bulanan: dict[int | None, list[dict]] = {}
    for title, values in tabs.items():
        t = title.strip()
        if t.lower().startswith(("rekap", "catatan", "template")):
            continue
        tgl = _ddmmyy(t) if len(t) == 6 else None
        if tgl:
            po = pertama_tanpa_barang(lambda p: _ddmmyy(p.tanggal) == tgl)
            if po:
                po.items = _items_rows(values, grouped=False).get(None, [])
        elif _no(t) is not None:
            po = pertama_tanpa_barang(lambda p: p.no == _no(t))
            if po:
                po.items = _items_rows(values, grouped=False).get(None, [])
        else:
            for k, v in _items_rows(values, grouped=True).items():
                bulanan.setdefault(k, []).extend(v)
    for no, items in bulanan.items():
        tgl = next((i["tgl"] for i in items if i.get("tgl")), None)
        po = (pertama_tanpa_barang(lambda p: p.no == no and tgl and _ddmmyy(p.tanggal) == tgl)
              or pertama_tanpa_barang(lambda p: p.no == no))
        if po:
            po.items = items
    return pos


def alias_supplier(rows: list[dict]) -> dict[str, str]:
    """Ejaan di file PO (huruf kecil) -> nama supplier baku, dari tab Supplier master."""
    out: dict[str, str] = {}
    for r in rows:
        baku = str(r.get("Nama Supplier", "")).strip()
        if not baku:
            continue
        out[_rapi(baku).lower()] = baku
        tanpa_kurung = re.sub(r"\s*\(.*?\)\s*", " ", baku).strip().lower()
        out.setdefault(tanpa_kurung, baku)  # "CV Contoh" = "CV Contoh (nama kontak)"
        for a in re.split(r"[;\n]+", str(r.get("Nama lain di file PO", ""))):
            if a.strip():
                out[_rapi(a).lower()] = baku
    return out


def _rapi(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


_SAPAAN = {"pak", "bu", "h", "hj", "haji", "tk", "toko", "tb", "ud", "cv", "pt", "the"}


def _token(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", text.lower()) if t not in _SAPAAN and len(t) > 1}


def nama_baku(vendor: str, alias: dict[str, str]) -> str:
    v = _rapi(vendor)
    for cand in (v, _rapi(re.sub(r"\(.*?\)", " ", v))):
        if cand.lower() in alias:
            return alias[cand.lower()]
    # "Budi" = "Pak Budi" (kata sama tanpa sapaan); "Sinar Kaca" = "Sinar Kusen Kaca" (>= 2 kata cocok).
    # Hanya dipakai bila cocok dengan tepat satu supplier.
    tok = _token(re.sub(r"\(.*?\)", " ", v))
    if tok:
        cocok = {b for a, b in alias.items() if tok == _token(a) or (len(tok) >= 2 and tok <= _token(a))}
        if len(cocok) == 1:
            return cocok.pop()
    return v


def _kunci_barang(uraian: str) -> str:
    return re.sub(r"\s+", " ", uraian.strip().lower())


TANPA_VENDOR = "(vendor tidak tercatat)"


def _total_item(it: dict) -> float:
    return it.get("total") or ((it.get("harga") or 0) * (it.get("volume") or 0)) or 0.0


def _bagi_vendor(p: PO, alias: dict[str, str]) -> dict[str, float]:
    """Nilai PO per supplier. Rekap tanpa nama vendor (format lama): dibagi menurut vendor di rincian barang."""
    if p.vendor:
        return {nama_baku(p.vendor, alias): p.total}
    out: dict[str, float] = {}
    for it in p.items:
        nama = nama_baku(it.get("vendor") or TANPA_VENDOR, alias)
        out[nama] = out.get(nama, 0.0) + _total_item(it)
    jumlah = sum(out.values())
    if jumlah > p.total > 0:  # rincian lebih besar dari Rekap (mis. ada retur): ikuti total Rekap
        out = {k: v * p.total / jumlah for k, v in out.items()}
    sisa = p.total - sum(out.values())
    if sisa > 1:
        out[TANPA_VENDOR] = out.get(TANPA_VENDOR, 0.0) + sisa
    return {k: v for k, v in out.items() if v}


def susun(per_proyek_po: dict[str, list[PO]], alias: dict[str, str]) -> dict:
    proyek, supplier, barang = [], {}, {}
    for nama_proyek, pos in per_proyek_po.items():
        aktif = [p for p in pos if not any(b in p.status.lower() for b in BATAL)]
        lunas = sum(p.total for p in aktif if any(x in p.status.lower() for x in LUNAS))
        total = sum(p.total for p in aktif)
        proyek.append({"Proyek": nama_proyek, "Jumlah PO": len(aktif), "Total": total,
                       "Sudah dibayar/selesai": lunas, "Belum dibayar": total - lunas})
        for p in aktif:
            for nama, nilai in _bagi_vendor(p, alias).items():
                s = supplier.setdefault(nama, {"Supplier": nama, "Jumlah PO": 0, "Total": 0.0, "Proyek": set()})
                s["Jumlah PO"] += 1
                s["Total"] += nilai
                s["Proyek"].add(nama_proyek)
            for it in p.items:
                k = (_kunci_barang(it["uraian"]), (it.get("satuan") or "").strip().lower())
                b = barang.setdefault(k, {"Barang": it["uraian"].strip(), "Satuan": (it.get("satuan") or "").strip(),
                                          "Volume": 0.0, "Total": 0.0, "Harga terendah": None,
                                          "Harga tertinggi": None, "Supplier": set(), "PO": set()})
                b["Volume"] += it.get("volume") or 0
                b["Total"] += _total_item(it)
                h = it.get("harga")
                if h:
                    b["Harga terendah"] = h if b["Harga terendah"] is None else min(b["Harga terendah"], h)
                    b["Harga tertinggi"] = h if b["Harga tertinggi"] is None else max(b["Harga tertinggi"], h)
                b["Supplier"].add(nama_baku(p.vendor or it.get("vendor") or TANPA_VENDOR, alias))
                b["PO"].add(id(p))
    sup = sorted(supplier.values(), key=lambda s: -s["Total"])
    for s in sup:
        s["Proyek"] = "; ".join(sorted(s["Proyek"]))
    bar = sorted(barang.values(), key=lambda b: -b["Total"])
    for b in bar:
        b["Supplier"] = "; ".join(sorted(b["Supplier"]))
        b["Jumlah PO"] = len(b.pop("PO"))
    return {"proyek": proyek, "supplier": sup, "barang": bar}


def cek_file_po(rekap: list[list[str]], pos: list[PO], alias: dict[str, str]) -> list[str]:
    """Hal yang perlu dirapikan di file PO (aturan CLAUDE.md: selisih rincian vs Rekap harus Rp 0)."""
    out: list[str] = []
    hm = header_map(rekap[0]) if rekap else {}
    nomor: dict[int, int] = {}
    for p in pos:
        nomor[p.no] = nomor.get(p.no, 0) + 1
    for no, n in nomor.items():
        if n > 1:
            out.append(f"No PO {no} dipakai {n} kali di Rekap Payment.")
    baku = set(alias.values())
    for p in pos:
        label = f"PO {p.no} ({p.tanggal}, {p.vendor or 'vendor kosong'}, {_rp(p.total)})"
        if p.vendor and nama_baku(p.vendor, alias) not in baku:
            out.append(f"{label}: nama vendor belum ada di tab Supplier master.")
        if not p.items:
            out.append(f"{label}: rincian barang tidak ditemukan.")
            continue
        rincian = sum(_total_item(i) for i in p.items)
        if rincian and abs(rincian - p.total) >= 1:
            out.append(f"{label}: rincian barang {_rp(rincian)}, selisih {_rp(rincian - p.total)}.")
    asing = sorted({nama_baku(i["vendor"], alias) for p in pos if not p.vendor for i in p.items
                    if i.get("vendor") and nama_baku(i["vendor"], alias) not in baku})
    if asing:
        out.append("Nama vendor di rincian yang belum ada di tab Supplier master: " + ", ".join(asing) + ".")
    if "no" in hm and "total" in hm:
        for r in range(1, len(rekap)):
            if _cell(rekap, r, hm["no"]).upper().startswith("TOTAL"):
                tercatat = angka_rp(_cell(rekap, r, hm["total"])) or 0.0
                jumlah = sum(p.total for p in pos)
                if abs(tercatat - jumlah) >= 1:
                    out.append(f"Baris TOTAL Rekap Payment {_rp(tercatat)}, tapi jumlah semua baris PO "
                               f"{_rp(jumlah)} (selisih {_rp(jumlah - tercatat)}).")
                break
    return out


PROYEK_KOL = ["Proyek", "Jumlah PO", "Total", "Sudah dibayar/selesai", "Belum dibayar"]
SUPPLIER_KOL = ["Supplier", "Jumlah PO", "Total", "Proyek"]
BARANG_KOL = ["Barang", "Satuan", "Volume", "Total", "Harga terendah", "Harga tertinggi", "Supplier", "Jumlah PO"]


def baris_laporan(hasil: dict, judul: str, catatan: list[str], temuan: list[tuple[str, str]] = ()) -> list[list]:
    def blok(nama, kol, rows):
        out = [[nama], kol]
        out += [[("" if r.get(k) is None else r.get(k)) for k in kol] for r in rows]
        return out + [[]]

    total = sum(p["Total"] for p in hasil["proyek"])
    rows = [[judul], [f"Total belanja: {_rp(total)}"], *[[c] for c in catatan], []]
    if temuan:
        rows += [["PERLU DICEK DI FILE PO"], ["Proyek", "Temuan"], *[[a, b] for a, b in temuan], []]
    rows += blok("PER PROYEK", PROYEK_KOL, hasil["proyek"])
    rows += blok("PER SUPPLIER", SUPPLIER_KOL, hasil["supplier"])
    rows += blok("PER BARANG (dari detail PO; baris tanpa harga dihitung volumenya saja)", BARANG_KOL, hasil["barang"])
    return rows


def ringkasan(hasil: dict, bulan: str, temuan: list[tuple[str, str]] = ()) -> str:
    total = sum(p["Total"] for p in hasil["proyek"])
    lines = [f"📊 *Laporan pembelian {bulan}*", f"Total: *{_rp(total)}*"]
    for p in hasil["proyek"]:
        lines.append(f"- {p['Proyek']}: {_rp(p['Total'])} ({p['Jumlah PO']} PO, belum dibayar {_rp(p['Belum dibayar'])})")
    if hasil["supplier"]:
        lines.append("Supplier terbesar: " + ", ".join(f"{s['Supplier']} {_rp(s['Total'])}" for s in hasil["supplier"][:3]))
    if hasil["barang"]:
        lines.append("Barang terbesar: " + ", ".join(f"{b['Barang']} {_rp(b['Total'])}" for b in hasil["barang"][:3]))
    if temuan:
        lines.append(f"\n⚠️ *{len(temuan)} hal perlu dicek di file PO:*")
        lines += [f"- {t}" for _, t in temuan[:6]]
        if len(temuan) > 6:
            lines.append(f"- ...dan {len(temuan) - 6} lagi (lihat tab laporan)")
    return "\n".join(lines)


def nama_bulan(tahun: int, bulan: int) -> str:
    return f"{MONTHS[bulan][0].title()} {tahun}"


class Laporan:
    def __init__(self, settings, sheets):
        self.s, self.sheets = settings, sheets

    def _baca_file(self, f: dict):
        if f.get("mimeType") == XLSX_MIME:
            data = self.sheets.baca_xlsx(f["id"])
            titles = list(data)
        else:
            sh = self.sheets.gc.open_by_key(f["id"])
            titles = [w.title for w in sh.worksheets()]
            data = None
        rekap_t = next((t for t in titles if t.strip().lower().startswith("rekap")), None)
        if not rekap_t:
            return None
        if data is None:
            res = sh.values_batch_get([f"'{t}'" for t in titles]).get("valueRanges", [])
            data = {t: (vr.get("values") or []) for t, vr in zip(titles, res)}
        rekap = data.pop(rekap_t)
        return rekap, parse_file_po(rekap, data)

    def buat(self, tahun: int, bulan: int, now: datetime) -> tuple[str, str]:
        """Tulis tab laporan. Kembalikan (ringkasan WA, link)."""
        per_proyek, catatan, temuan = {}, [], []
        alias = alias_supplier(self.sheets._records("Supplier"))
        for p in self.s.projects:
            try:
                files = self.sheets.po_files_laporan(p, date(tahun, bulan, 1))
            except Exception:
                log.warning("Gagal membuka folder P.O %s", p.nama, exc_info=True)
                catatan.append(f"Gagal membuka folder P.O {p.nama} (cek akses bot ke folder).")
                continue
            if not files:
                catatan.append(f"File PO {nama_bulan(tahun, bulan)} untuk {p.nama} belum ada.")
            for f, utama in files:
                label = p.nama if utama else f"{p.nama} - {f['name']}"
                try:
                    pos = self._baca_file(f)
                except Exception:
                    log.warning("Gagal membaca %s", f.get("name"), exc_info=True)
                    catatan.append(f"Gagal membaca {f.get('name')}.")
                    continue
                if pos is None:
                    catatan.append(f"Tab Rekap Payment tidak ditemukan di {f.get('name')}.")
                    continue
                rekap, pos = pos
                per_proyek[label] = pos
                temuan += [(label, t) for t in cek_file_po(rekap, pos, alias)]
        hasil = susun(per_proyek, alias)
        judul = f"Laporan pembelian {nama_bulan(tahun, bulan)}"
        catatan.insert(0, f"Dibuat otomatis oleh bot {now:%Y-%m-%d %H:%M}. Sumber: file PO di folder P.O tiap proyek. "
                          "PO berstatus batal/ditolak tidak dihitung.")
        rows = baris_laporan(hasil, judul, catatan, temuan)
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
        return ringkasan(hasil, nama_bulan(tahun, bulan), temuan) + f"\nDetail: {link}", link
