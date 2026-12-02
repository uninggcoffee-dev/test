"""Akses Google Sheets: spreadsheet master (supplier, barang, permintaan, draf PO) dan file PO bulanan proyek.

Fungsi `plan_*` murni (tanpa jaringan) supaya mudah dites; kelas `Sheets` menjalankannya ke Google Sheets.
Agent hanya menambah baris PO baru dan mengubah status; baris lama tidak pernah dihapus, folder Finance tidak disentuh,
dan file Drive baru tidak dibuat.
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from .config import Project, Settings

MONTHS: dict[int, list[str]] = {
    1: ["JANUARI", "JAN", "JANUARY"], 2: ["FEBRUARI", "FEB", "FEBRUARY"], 3: ["MARET", "MAR", "MARCH"],
    4: ["APRIL", "APR"], 5: ["MEI", "MAY"], 6: ["JUNI", "JUN", "JUNE"], 7: ["JULI", "JUL", "JULY"],
    8: ["AGUSTUS", "AGU", "AGT", "AUG", "AUGUST"], 9: ["SEPTEMBER", "SEP", "SEPT"],
    10: ["OKTOBER", "OKT", "OCT", "OCTOBER"], 11: ["NOVEMBER", "NOV"], 12: ["DESEMBER", "DES", "DEC", "DECEMBER"],
}

PERMINTAAN_HEADER = ["ID", "Tanggal", "Proyek", "Peminta", "Nomor peminta", "Barang", "Tanggal butuh",
                     "Lokasi kirim", "Status", "Catatan"]
DRAF_HEADER = ["ID", "Dibuat", "Proyek", "File PO", "File ID", "No PO", "Vendor", "Total", "Rincian",
               "Pembanding", "Peminta", "Nomor peminta", "Status", "Draf pesan supplier", "Notif terkirim",
               "Diputuskan", "Nota", "Dibayar", "Diterima", "Janji kirim", "Peringatan harga", "Harga master",
               "Bukti"]
REKAM_HEADER = ["Tanggal", "PO", "Supplier", "Batas kirim", "Diterima", "Tepat waktu", "Kondisi"]
PENAWARAN_HEADER = ["ID", "Dibuat", "Proyek", "ID permintaan", "Supplier", "Nomor supplier", "Barang",
                    "Lokasi kirim", "Tanggal butuh", "Harga maks", "Status", "Penawaran", "Total", "Ongkir",
                    "Waktu kirim", "Cara bayar", "Putaran tawar", "Peminta", "Nomor peminta", "Diperbarui", "Catatan"]
PENDING = "Menunggu Persetujuan"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


# ---------------------------------------------------------------- helper murni

def words(title: str) -> list[str]:
    return re.findall(r"[A-Z0-9]+", title.upper())


def pick_po_file(files: list[dict], project: Project, when: date) -> dict | None:
    """Pilih file 'PO <BULAN> <PROYEK> <TAHUN>' untuk bulan itu. Versi '- REVISI' diutamakan."""
    tokens = set(MONTHS[when.month])
    name_words = set(words(project.nama_file))
    cands = []
    for f in files:
        w = words(f.get("name", ""))
        if not w or w[0] not in ("PO", "P"):
            continue
        if not tokens & set(w) or str(when.year) not in w:
            continue
        if name_words and not name_words <= set(w):
            continue
        cands.append(f)
    if not cands:
        return None
    cands.sort(key=lambda f: ("REVISI" in words(f.get("name", "")), f.get("modifiedTime", "")), reverse=True)
    return cands[0]


def _norm_header(h: str) -> str:
    return re.sub(r"[^a-z ]", "", (h or "").lower()).strip()


def header_map(header: list[str]) -> dict[str, int]:
    """Petakan judul kolom ke indeks. Mendukung variasi judul di file tim."""
    m: dict[str, int] = {}
    for i, h in enumerate(header):
        n = _norm_header(h)
        if not n:
            continue
        if n.startswith("no") and "no" not in m and "nomor" not in n:
            m["no"] = i
        elif n.startswith("tanggal") and "tanggal" not in m:
            m["tanggal"] = i
        elif "vendor" in n and "vendor" not in m:
            m["vendor"] = i
        elif n.startswith("total") and "total" not in m:
            m["total"] = i
        elif (n.startswith("status") or "selesai" in n) and "status" not in m:
            m["status"] = i
        elif n.startswith("keterangan") and "keterangan" not in m:
            m["keterangan"] = i
        elif n.startswith("uraian"):
            m["uraian"] = i
        elif n.startswith("satuan"):
            m["satuan"] = i
        elif n.startswith("volume"):
            m["volume"] = i
        elif n.startswith("harga"):
            m["harga"] = i
    return m


def col_letter(idx: int) -> str:
    s, idx = "", idx + 1
    while idx:
        idx, r = divmod(idx - 1, 26)
        s = chr(65 + r) + s
    return s


def _cell(rows: list[list[Any]], r: int, c: int) -> str:
    try:
        return str(rows[r][c]).strip()
    except IndexError:
        return ""


def _is_number(s: str) -> bool:
    return bool(re.fullmatch(r"\d+(\.0+)?", s.strip()))


@dataclass
class RekapPlan:
    row: int                    # indeks baris 0-based di sheet
    no: int                     # nomor PO
    insert: bool                # perlu sisipkan baris baru dulu
    updates: list[tuple[int, Any]]  # (kolom, nilai)


def plan_rekap_write(values: list[list[str]], formulas: list[list[str]], tanggal: str, vendor: str,
                     total: float, status: str, keterangan: str) -> RekapPlan:
    """Cari baris kosong pertama di Rekap Payment (No terisi, Tanggal & Vendor kosong), atau baris baru."""
    hm = header_map(values[0] if values else [])
    for key in ("no", "tanggal", "vendor", "total", "status"):
        if key not in hm:
            raise ValueError(f"Kolom '{key}' tidak ditemukan di Rekap Payment")
    c_no, c_tgl, c_ven = hm["no"], hm["tanggal"], hm["vendor"]
    last_no, target, total_row = 0, None, None
    for r in range(1, len(values)):
        no = _cell(values, r, c_no)
        if no.upper().startswith("TOTAL"):
            total_row = r
            break
        if _is_number(no):
            if not _cell(values, r, c_tgl) and not _cell(values, r, c_ven):
                if target is None:
                    target = (r, int(float(no)))
            else:
                last_no = max(last_no, int(float(no)))
    insert = False
    if target is None:
        r = total_row if total_row is not None else len(values)
        target, insert = (r, last_no + 1), True
    row, no = target
    updates: list[tuple[int, Any]] = [(c_tgl, tanggal), (c_ven, vendor), (hm["status"], status)]
    if insert:
        updates.append((c_no, no))
    total_formula = _cell(formulas, row, hm["total"]) if not insert else ""
    if not total_formula.startswith("="):
        updates.append((hm["total"], total))
    if "keterangan" in hm and keterangan:
        updates.append((hm["keterangan"], keterangan))
    return RekapPlan(row=row, no=no, insert=insert, updates=updates)


def plan_detail_write(values: list[list[str]], formulas: list[list[str]], items: list[dict], vendor: str,
                      tanggal: str, po_no: int | None, start_after_last: bool) -> list[tuple[int, int, Any]]:
    """Tulis baris barang ke tab detail/per-PO, mengikuti kolom yang sudah ada. Rumus TOTAL tidak ditimpa."""
    hm = header_map(values[0] if values else [])
    if "uraian" not in hm:
        raise ValueError("Kolom URAIAN tidak ditemukan")
    c_ur = hm["uraian"]
    start = 1
    if start_after_last:
        for r in range(len(values) - 1, 0, -1):
            if _cell(values, r, c_ur):
                start = r + 1
                break
    else:
        # tab per-PO: baris pertama yang uraiannya kosong
        for r in range(1, len(values) + 1):
            if not _cell(values, r, c_ur) and not _cell(values, r, hm.get("no", 0)).upper().startswith("TOTAL"):
                start = r
                break
    out: list[tuple[int, int, Any]] = []
    vendor_col = hm.get("vendor", hm.get("keterangan"))
    for i, it in enumerate(items):
        r = start + i
        if _cell(values, r, hm.get("no", 0)).upper().startswith("TOTAL"):
            raise ValueError("Tab detail penuh (sudah sampai baris TOTAL)")
        if "no" in hm:
            if start_after_last:
                if i == 0 and po_no is not None:
                    out.append((r, hm["no"], po_no))
            else:
                out.append((r, hm["no"], i + 1))
        out.append((r, c_ur, it["uraian"]))
        if "satuan" in hm:
            out.append((r, hm["satuan"], it.get("satuan", "")))
        if "volume" in hm:
            out.append((r, hm["volume"], it.get("volume", "")))
        if vendor_col is not None and (i == 0 or "vendor" in hm or not start_after_last):
            out.append((r, vendor_col, vendor))
        if "keterangan" in hm and "vendor" in hm and it.get("keterangan"):
            out.append((r, hm["keterangan"], it["keterangan"]))
        if "harga" in hm:
            out.append((r, hm["harga"], it.get("harga", "")))
        if "total" in hm and not _cell(formulas, r, hm["total"]).startswith("="):
            out.append((r, hm["total"], round(float(it.get("harga") or 0) * float(it.get("volume") or 0))))
        if "tanggal" in hm:
            out.append((r, hm["tanggal"], tanggal))
    return out


def rekap_total_formula(values: list[list[str]], tab_title: str) -> str | None:
    """Rumus Total P.O di Rekap yang menunjuk sel TOTAL tab per-PO, mis. ='3'!G25 (seperti yang dipakai tim)."""
    hm = header_map(values[0] if values else [])
    if "total" not in hm:
        return None
    for r in range(1, len(values)):
        if _cell(values, r, hm.get("no", 0)).upper().startswith("TOTAL"):
            return f"='{tab_title}'!{col_letter(hm['total'])}{r + 1}"
    return None


def match_score(query: str, *fields: str) -> int:
    q = [t for t in re.findall(r"\w+", query.lower()) if t]
    hay = " ".join(f.lower() for f in fields if f)
    return sum(1 for t in q if t in hay)


# ---------------------------------------------------------------- akses Google Sheets

GOOGLE_SCOPES = [
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
]


def _google_client(gspread, credentials: dict | None):
    """Pakai file kunci kalau diisi; kalau tidak, pakai akun layanan bawaan Cloud Run."""
    if credentials:
        return gspread.service_account_from_dict(credentials, scopes=GOOGLE_SCOPES)
    import google.auth
    creds, _ = google.auth.default(scopes=GOOGLE_SCOPES)
    return gspread.authorize(creds)


class Sheets:
    CACHE_SECONDS = 300

    def __init__(self, settings: Settings, gc=None):
        import gspread  # impor di sini supaya tes helper tidak butuh kredensial
        self.s = settings
        self.gc = gc or _google_client(gspread, settings.google_credentials)
        self._master = None
        self._cache: dict[str, tuple[float, list[dict]]] = {}

    # --- master
    @property
    def master(self):
        if self._master is None:
            self._master = self.gc.open_by_key(self.s.master_sheet_id)
        return self._master

    def _tab(self, title: str, header: list[str]):
        try:
            return self.master.worksheet(title)
        except Exception:
            ws = self.master.add_worksheet(title=title, rows=1000, cols=len(header))
            ws.append_row(header)
            return ws

    def _records(self, title: str) -> list[dict]:
        hit = self._cache.get(title)
        if hit and time.time() - hit[0] < self.CACHE_SECONDS:
            return hit[1]
        rows = self.master.worksheet(title).get_all_records()
        self._cache[title] = (time.time(), rows)
        return rows

    def cari_barang(self, query: str, limit: int = 12) -> list[dict]:
        rows = self._records("Barang")
        scored = [(match_score(query, str(r.get("Nama Barang", ""))), r) for r in rows]
        scored = [x for x in scored if x[0] > 0]
        scored.sort(key=lambda x: (-x[0], -int(x[1].get("Jumlah pembelian") or 0)))
        return [r for _, r in scored[:limit]]

    def cari_supplier(self, query: str, limit: int = 8) -> list[dict]:
        rows = self._records("Supplier")
        scored = [(match_score(query, str(r.get("Nama Supplier", "")), str(r.get("Nama lain di file PO", "")),
                               str(r.get("Barang / jasa utama", ""))), r) for r in rows]
        scored = [x for x in scored if x[0] > 0]
        scored.sort(key=lambda x: -x[0])
        rekam = self.rekam_supplier()
        out = []
        for _, r in scored[:limit]:
            nama = str(r.get("Nama Supplier", "")).strip().lower()
            out.append({**r, "Rekam jejak bot": rekam.get(nama, "belum ada data")})
        return out

    def barang_master(self) -> list[dict]:
        return self._records("Barang")

    def perbarui_harga_barang(self, cocok: list[dict], vendor: str, proyek: str, tanggal: str) -> int:
        """Setelah PO disetujui: perbarui harga terakhir/terendah/tertinggi, supplier, jumlah pembelian di tab Barang."""
        from .harga import angka_rp
        ws = self.master.worksheet("Barang")
        rows = ws.get_all_values()
        if not rows:
            return 0
        hm = {h: i for i, h in enumerate(rows[0])}
        need = ("Kode", "Harga terakhir", "Harga terendah", "Harga tertinggi", "Supplier terakhir", "Supplier lain",
                "Jumlah pembelian", "Proyek", "Tanggal terakhir")
        if any(h not in hm for h in need):
            raise LookupError("judul kolom tab Barang berubah")
        by_kode = {r[hm["Kode"]]: i for i, r in enumerate(rows[1:], start=2) if len(r) > hm["Kode"]}
        data, n = [], 0
        for c in cocok:
            i = by_kode.get(str(c.get("kode")))
            if not i:
                continue
            r = rows[i - 1] + [""] * len(rows[0])
            harga = float(c["harga"])
            lo, hi = angka_rp(r[hm["Harga terendah"]]), angka_rp(r[hm["Harga tertinggi"]])
            lama = r[hm["Supplier terakhir"]].strip()
            lain = [x.strip() for x in r[hm["Supplier lain"]].split(";") if x.strip()]
            if lama and lama.lower() != vendor.lower() and lama not in lain:
                lain.append(lama)
            lain = [x for x in lain if x.lower() != vendor.lower()]
            proyeks = [x.strip() for x in r[hm["Proyek"]].split(";") if x.strip()]
            if proyek and proyek not in proyeks:
                proyeks.append(proyek)
            try:
                jumlah = int(float(r[hm["Jumlah pembelian"]] or 0)) + 1
            except ValueError:
                jumlah = 1
            baru = {"Harga terakhir": harga, "Harga terendah": min(harga, lo or harga),
                    "Harga tertinggi": max(harga, hi or harga), "Supplier terakhir": vendor,
                    "Supplier lain": "; ".join(lain), "Jumlah pembelian": jumlah, "Proyek": "; ".join(proyeks),
                    "Tanggal terakhir": tanggal}
            data += [{"range": f"{col_letter(hm[k])}{i}", "values": [[v]]} for k, v in baru.items()]
            n += 1
        if data:
            ws.batch_update(data, value_input_option="USER_ENTERED")
            self._cache.pop("Barang", None)
        return n

    # --- rekam jejak supplier (diisi bot saat barang diterima)
    def catat_rekam(self, d: dict) -> None:
        ws = self._tab("Rekam Supplier", REKAM_HEADER)
        ws.append_row([d.get(h, "") for h in REKAM_HEADER], value_input_option="RAW")
        self._cache.pop("Rekam Supplier", None)

    def rekam_supplier(self) -> dict[str, str]:
        """Ringkasan per supplier: berapa kali tepat waktu dan berapa kali barang kurang/rusak."""
        try:
            rows = self._records("Rekam Supplier")
        except Exception:
            return {}
        return ringkas_rekam(rows)

    def nomor_supplier(self) -> dict[str, str]:
        """Nomor WA dari kolom 'Kontak WA' tab Supplier -> nama supplier baku. Satu sel boleh berisi beberapa nomor
        dipisah koma/garis miring."""
        from .config import normalize_number
        out: dict[str, str] = {}
        for r in self._records("Supplier"):
            nama = str(r.get("Nama Supplier", "")).strip()
            for raw in re.split(r"[,/;\n]+", str(r.get("Kontak WA", ""))):
                num = normalize_number(raw)
                if nama and len(num) >= 10:
                    out[num] = nama
        return out

    def kontak_supplier(self, nama: str) -> str:
        for r in self._records("Supplier"):
            if str(r.get("Nama Supplier", "")).strip().lower() == nama.strip().lower():
                return str(r.get("Kontak WA", "")).strip()
        return ""

    def catat_permintaan(self, proyek: str, peminta: str, nomor: str, barang: str, tanggal_butuh: str,
                         lokasi: str, catatan: str, now: datetime) -> str:
        ws = self._tab("Permintaan", PERMINTAAN_HEADER)
        n = len(ws.col_values(1))
        rid = f"REQ-{now:%y%m%d}-{n:03d}"
        ws.append_row([rid, now.strftime("%Y-%m-%d %H:%M"), proyek, peminta, nomor, barang, tanggal_butuh,
                       lokasi, "perlu_dibeli", catatan], value_input_option="RAW")
        return rid

    # --- file PO proyek
    def po_file(self, project: Project, when: date) -> dict | None:
        files = self.gc.list_spreadsheet_files(folder_id=project.folder_id)
        return pick_po_file(files, project, when)

    def _list_po_files(self, folder_id: str) -> list[dict]:
        """Google Sheet dan file Excel (.xlsx) di satu folder."""
        q = (f'parents in "{folder_id}" and trashed = false and '
             f'(mimeType = "application/vnd.google-apps.spreadsheet" or mimeType = "{XLSX_MIME}")')
        params = {"q": q, "pageSize": 1000, "supportsAllDrives": True, "includeItemsFromAllDrives": True,
                  "fields": "nextPageToken,files(id,name,mimeType,modifiedTime)"}
        files = []
        while True:
            res = self.gc.http_client.request("get", "https://www.googleapis.com/drive/v3/files", params=params).json()
            files += res.get("files", [])
            if not res.get("nextPageToken"):
                return files
            params["pageToken"] = res["nextPageToken"]

    def po_files_laporan(self, project: Project, when: date) -> list[tuple[dict, bool]]:
        """File PO bulan itu (Google Sheet atau Excel) dari folder utama dan folder tambahan."""
        out = []
        for i, fid in enumerate((project.folder_id, *project.folder_lain)):
            f = pick_po_file(self._list_po_files(fid), project, when)
            if f:
                out.append((f, i == 0))
        return out

    def baca_xlsx(self, file_id: str) -> dict[str, list[list[str]]]:
        """Unduh file Excel dari Drive dan kembalikan isi tiap tab sebagai teks (hanya dibaca)."""
        res = self.gc.http_client.request("get", f"https://www.googleapis.com/drive/v3/files/{file_id}",
                                          params={"alt": "media", "supportsAllDrives": True})
        return xlsx_values(res.content)

    def tulis_po(self, project: Project, when: datetime, vendor: str, items: list[dict], keterangan: str) -> dict:
        f = self.po_file(project, when.date())
        if not f:
            raise LookupError(f"File PO bulan {MONTHS[when.month][0].title()} {when.year} untuk {project.nama} "
                              f"belum ada di folder P.O. Minta Arif membuatnya dulu.")
        sh = self.gc.open_by_key(f["id"])
        tabs = sh.worksheets()
        rekap = next((w for w in tabs if w.title.strip().lower().startswith("rekap")), None)
        if rekap is None:
            raise LookupError(f"Tab Rekap Payment tidak ditemukan di {f['name']}")
        tanggal = when.strftime("%d-%m-%y")
        total = round(sum(float(i.get("harga") or 0) * float(i.get("volume") or 0) for i in items))
        values = rekap.get_all_values()
        formulas = rekap.get(value_render_option="FORMULA") or []
        plan = plan_rekap_write(values, formulas, tanggal, vendor, total, PENDING, keterangan)
        if plan.insert:
            rekap.insert_row([""], index=plan.row + 1)
        rekap.batch_update([{"range": f"{col_letter(c)}{plan.row + 1}", "values": [[v]]} for c, v in plan.updates],
                           value_input_option="RAW")

        # Detail barang: tab per-PO (nama tab = nomor PO) bila ada, kalau tidak tab detail bulanan.
        detail_tab = next((w for w in tabs if w.title.strip() == str(plan.no)), None)
        per_po = detail_tab is not None
        if not per_po:
            for w in tabs:
                t = w.title.strip()
                if w is rekap or t.isdigit() or t.lower().startswith(("catatan", "template")):
                    continue
                head = w.row_values(1)
                if any(_norm_header(h).startswith("uraian") for h in head):
                    detail_tab = w
                    break
        # Tidak ada tab per-PO maupun tab detail bulanan: buat tab per-PO dari tab TEMPLATE (bila ada).
        template = next((w for w in tabs if w.title.strip().lower().startswith("template")), None)
        if detail_tab is None and template is not None:
            detail_tab = sh.duplicate_sheet(template.id, insert_sheet_index=len(tabs), new_sheet_name=str(plan.no))
            per_po = True
        lokasi_detail = "Keterangan Rekap Payment"
        if detail_tab is not None:
            dv = detail_tab.get_all_values()
            df = detail_tab.get(value_render_option="FORMULA") or []
            cells = plan_detail_write(dv, df, items, vendor, tanggal, plan.no, start_after_last=not per_po)
            detail_tab.batch_update([{"range": f"{col_letter(c)}{r + 1}", "values": [[v]]} for r, c, v in cells],
                                    value_input_option="RAW")
            lokasi_detail = f"tab {detail_tab.title}"
            if per_po:
                ref = rekap_total_formula(dv, detail_tab.title)
                hm_r = header_map(values[0])
                if ref and not _cell(formulas, plan.row, hm_r["total"]).startswith("="):
                    rekap.update_acell(f"{col_letter(hm_r['total'])}{plan.row + 1}", ref)
        return {"file": f["name"], "file_id": f["id"], "no": plan.no, "total": total, "detail": lokasi_detail,
                "url": f"https://docs.google.com/spreadsheets/d/{f['id']}"}

    def update_status_po(self, file_id: str, no: int, status: str, catatan: str) -> None:
        sh = self.gc.open_by_key(file_id)
        rekap = next(w for w in sh.worksheets() if w.title.strip().lower().startswith("rekap"))
        values = rekap.get_all_values()
        hm = header_map(values[0])
        for r in range(1, len(values)):
            if _cell(values, r, hm["no"]) in (str(no), f"{no}.0"):
                data = [{"range": f"{col_letter(hm['status'])}{r + 1}", "values": [[status]]}]
                if "keterangan" in hm and catatan:
                    old = _cell(values, r, hm["keterangan"])
                    data.append({"range": f"{col_letter(hm['keterangan'])}{r + 1}",
                                 "values": [[f"{old}; {catatan}" if old else catatan]]})
                rekap.batch_update(data, value_input_option="RAW")
                return
        raise LookupError(f"PO no {no} tidak ditemukan di Rekap Payment")

    def rekap_bulan(self, project: Project, when: date) -> dict:
        f = self.po_file(project, when)
        if not f:
            return {"error": "File PO bulan itu belum ada"}
        sh = self.gc.open_by_key(f["id"])
        rekap = next(w for w in sh.worksheets() if w.title.strip().lower().startswith("rekap"))
        rows = [r for r in rekap.get_all_values()[1:] if len(r) > 2 and (r[1].strip() or r[2].strip())]
        return {"file": f["name"], "baris": rows[:80]}

    # --- draf PO (antrian persetujuan)
    def tambah_draf(self, d: dict) -> None:
        ws = self._tab("Draf PO", DRAF_HEADER)
        ws.append_row([d.get(h, "") for h in DRAF_HEADER], value_input_option="RAW")

    def _draf_rows(self):
        ws = self._tab("Draf PO", DRAF_HEADER)
        rows = ws.get_all_values()
        if rows and len(rows[0]) < len(DRAF_HEADER):  # tab lama: tambah judul kolom baru
            ws.update(f"A1:{col_letter(len(DRAF_HEADER) - 1)}1", [DRAF_HEADER])
            rows[0] = list(DRAF_HEADER)
        return ws, rows

    def ambil_draf(self, draf_id: str) -> dict | None:
        _, rows = self._draf_rows()
        for r in rows[1:]:
            if r and r[0] == draf_id:
                return dict(zip(DRAF_HEADER, r + [""] * (len(DRAF_HEADER) - len(r))))
        return None

    def daftar_draf(self, status: str | None = PENDING) -> list[dict]:
        _, rows = self._draf_rows()
        out = [dict(zip(DRAF_HEADER, r + [""] * (len(DRAF_HEADER) - len(r)))) for r in rows[1:] if r]
        return [d for d in out if status is None or d["Status"] == status]

    def ubah_draf(self, draf_id: str, **fields: str) -> None:
        ws, rows = self._draf_rows()
        for i, r in enumerate(rows[1:], start=2):
            if r and r[0] == draf_id:
                data = [{"range": f"{col_letter(DRAF_HEADER.index(k))}{i}", "values": [[v]]} for k, v in fields.items()]
                ws.batch_update(data, value_input_option="RAW")
                return
        raise LookupError(draf_id)

    # --- penawaran supplier (tanya harga & tawar)
    def _penawaran_rows(self):
        ws = self._tab("Penawaran", PENAWARAN_HEADER)
        return ws, ws.get_all_values()

    def tambah_penawaran(self, d: dict) -> None:
        ws = self._tab("Penawaran", PENAWARAN_HEADER)
        ws.append_row([d.get(h, "") for h in PENAWARAN_HEADER], value_input_option="RAW")

    def daftar_penawaran(self, **filters: str) -> list[dict]:
        _, rows = self._penawaran_rows()
        out = [dict(zip(PENAWARAN_HEADER, r + [""] * (len(PENAWARAN_HEADER) - len(r)))) for r in rows[1:] if r]
        return [d for d in out if all(str(d.get(k, "")) == str(v) for k, v in filters.items())]

    def ubah_penawaran(self, pid: str, **fields: Any) -> None:
        ws, rows = self._penawaran_rows()
        for i, r in enumerate(rows[1:], start=2):
            if r and r[0] == pid:
                data = [{"range": f"{col_letter(PENAWARAN_HEADER.index(k))}{i}", "values": [[v]]}
                        for k, v in fields.items()]
                ws.batch_update(data, value_input_option="RAW")
                return
        raise LookupError(pid)


def _xlsx_cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.strftime("%d-%m-%y")
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v)


def xlsx_values(data: bytes) -> dict[str, list[list[str]]]:
    """Isi file .xlsx (nilai tersimpan, bukan rumus) per tab, dalam bentuk teks seperti Google Sheets."""
    import io

    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    try:
        out = {}
        for ws in wb.worksheets:
            rows = [[_xlsx_cell(c) for c in row] for row in ws.iter_rows(values_only=True)]
            while rows and not any(rows[-1]):
                rows.pop()
            out[ws.title] = rows
        return out
    finally:
        wb.close()


def ringkas_rekam(rows: list[dict]) -> dict[str, str]:
    agg: dict[str, list[int]] = {}
    for r in rows:
        nama = str(r.get("Supplier", "")).strip().lower()
        if not nama:
            continue
        a = agg.setdefault(nama, [0, 0, 0, 0])  # kiriman, dinilai waktunya, tepat waktu, masalah
        a[0] += 1
        tepat = str(r.get("Tepat waktu", "")).strip().lower()
        if tepat in ("ya", "tidak"):
            a[1] += 1
            a[2] += tepat == "ya"
        a[3] += str(r.get("Kondisi", "")).strip().lower() not in ("", "sesuai")
    return {k: (f"{a[0]} kiriman; tepat waktu {a[2]}/{a[1]}" if a[1] else f"{a[0]} kiriman") +
               f"; kurang/rusak {a[3]}x" for k, a in agg.items()}


def rincian_text(items: list[dict]) -> str:
    return json.dumps(items, ensure_ascii=False)
