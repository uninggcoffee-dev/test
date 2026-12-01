"""Pekerjaan berkala (tiap 15 menit, hanya jam 07.00-20.00 WIB), tanpa AI:

- Pengingat PO yang belum disetujui Arif.
- PO kecil lolos otomatis bila Arif tidak menjawab (keputusan Arif 2026-12-01: maks Rp 2 juta, setelah 4 jam,
  total maks Rp 5 juta per hari). Arif selalu dikabari.
- Pengingat barang belum datang setelah lewat batas janji kirim (ke Arif, peminta, penerima barang). Batasnya jam 17.00
  pada tanggal janji, kecuali ada jam khusus kirim malam/lembur (keputusan Arif 2026-12-01).
- Pengingat nota yang belum dibayar ke keuangan.
Setiap pengingat dikirim paling banyak sekali per hari per PO.
- Rekap pagi untuk Arif (sekali sehari, putaran pertama sebelum jam 09.00).
- Laporan bulanan di spreadsheet master diperbarui tiap pagi; tanggal 1 laporan bulan lalu dikirim ke Arif.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta

from .kirim import batas_kirim
from .payments import APPROVED, diterima_ok
from .sheets import PENDING

log = logging.getLogger(__name__)

JAM_KERJA = range(7, 20)


def _rp(n) -> str:
    try:
        return "Rp " + f"{round(float(n)):,}".replace(",", ".")
    except (TypeError, ValueError):
        return str(n or "-")


def _angka(v) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


def _waktu(text: str) -> datetime | None:
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d", "%d-%m-%y %H:%M"):
        try:
            return datetime.strptime((text or "").strip()[:16], fmt)
        except ValueError:
            continue
    return None


def _diputuskan(d: dict) -> datetime | None:
    try:
        return datetime.strptime((d.get("Diputuskan") or "")[:14], "%d-%m-%y %H:%M")
    except ValueError:
        return None


def rekap_pagi(semua: list[dict], now: datetime) -> str:
    """Ringkasan pagi untuk Arif dari tab Draf PO (PO yang lewat bot)."""
    def daftar(rows, fmt, maks=5):
        out = [fmt(d) for d in rows[:maks]]
        if len(rows) > maks:
            out.append(f"  ...dan {len(rows) - maks} lagi")
        return "\n".join(out)

    menunggu = [d for d in semua if d["Status"] == PENDING]
    aktif = [d for d in semua if d["Status"] == APPROVED]
    belum_terima = [d for d in aktif if not diterima_ok(d) and batas_kirim(d.get("Janji kirim"))]
    hari_ini = [d for d in belum_terima if batas_kirim(d["Janji kirim"]).date() == now.date()]
    telat = [d for d in belum_terima if batas_kirim(d["Janji kirim"]) < now]
    nota = [d for d in aktif if d.get("Nota") and not d.get("Dibayar")]
    senin = (now - timedelta(days=now.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    per_proyek: dict[str, float] = {}
    for d in semua:
        w = _diputuskan(d)
        if d["Status"] in (APPROVED, "Selesai") and w and w >= senin:
            per_proyek[d.get("Proyek") or "-"] = per_proyek.get(d.get("Proyek") or "-", 0) + _angka(d.get("Total"))

    bagian = [f"☀️ *Rekap pagi {now:%d-%m-%Y}*"]
    if menunggu:
        bagian.append(f"*Menunggu persetujuan Bapak: {len(menunggu)} PO* "
                      f"({_rp(sum(_angka(d.get('Total')) for d in menunggu))})\n"
                      + daftar(menunggu, lambda d: f"- {d['ID']}: {d['Vendor']}, {_rp(d.get('Total'))}"))
    if hari_ini:
        bagian.append("*Barang dijadwalkan datang hari ini:*\n" + daftar(
            hari_ini, lambda d: f"- {d['ID']}: {d['Vendor']} (sebelum {batas_kirim(d['Janji kirim']):%H.%M})"))
    if telat:
        bagian.append("*Barang telat, belum diterima:*\n" + daftar(
            telat, lambda d: f"- {d['ID']}: {d['Vendor']} (janji {batas_kirim(d['Janji kirim']):%d-%m %H.%M})"))
    if nota:
        bagian.append(f"*Nota belum dibayar: {len(nota)}* ({_rp(sum(_angka(d.get('Total')) for d in nota))})\n"
                      + daftar(nota, lambda d: f"- {d['ID']}: {d['Vendor']}, {_rp(d.get('Total'))}"))
    if per_proyek:
        bagian.append("*Belanja disetujui minggu ini:*\n" + "\n".join(
            f"- {p}: {_rp(v)}" for p, v in sorted(per_proyek.items())))
    if len(bagian) == 1:
        bagian.append("Tidak ada PO yang menunggu, barang telat, atau nota yang belum dibayar.")
    return "\n\n".join(bagian)


class Jadwal:
    def __init__(self, settings, sheets, approvals, store, notify_internal, laporan=None):
        self.s, self.sheets, self.approvals, self.store = settings, sheets, approvals, store
        self.notify = notify_internal
        self.laporan = laporan

    def _laporan_bulanan(self, now: datetime, done: list[str]) -> None:
        """Tiap pagi: perbarui laporan bulan berjalan. Tanggal 1: laporan final bulan lalu dikirim ke Arif."""
        if not self.laporan or not self._sekali_sehari("laporan", now):
            return
        try:
            if now.day == 1:
                th, bl = (now.year - 1, 12) if now.month == 1 else (now.year, now.month - 1)
                teks, _ = self.laporan.buat(th, bl, now)
                self.notify(self.s.owner_number, teks)
                done.append(f"laporan:{th}-{bl:02d}")
            self.laporan.buat(now.year, now.month, now)
            done.append(f"laporan:{now:%Y-%m}")
        except Exception:
            log.exception("Laporan bulanan gagal")

    def _sekali_sehari(self, kunci: str, now: datetime) -> bool:
        k = f"ingat:{kunci}:{now:%Y-%m-%d}"
        if self.store.get(k, max_age=2 * 86400):
            return False
        self.store.put(k, "1")
        return True

    def tick(self, now: datetime) -> list[str]:
        """Jalankan satu putaran. Kembalikan daftar tindakan (untuk log/tes)."""
        if now.hour not in JAM_KERJA:
            return []
        done: list[str] = []
        semua = self.sheets.daftar_draf(None)
        if now.hour < 9 and self._sekali_sehari("rekap_pagi", now):
            self.notify(self.s.owner_number, rekap_pagi(semua, now))
            done.append("rekap_pagi")
        if now.hour < 9:
            self._laporan_bulanan(now, done)
        # Total yang sudah lolos otomatis hari ini dihitung dari sheet (bukan memori), supaya batas harian
        # tetap berlaku walaupun server dimulai ulang.
        hari_ini = f"{now:%d-%m-%y}"
        auto_total = sum(_angka(d.get("Total")) for d in semua
                         if "otomatis" in (d.get("Diputuskan") or "") and (d.get("Diputuskan") or "").startswith(hari_ini))
        for d in semua:
            total = _angka(d.get("Total"))
            dibuat = _waktu(d.get("Dibuat", ""))
            # 1. PO menunggu persetujuan
            if d["Status"] == PENDING and dibuat:
                umur = (now - dibuat).total_seconds() / 3600
                if (0 < total <= self.s.auto_approve_max and umur >= self.s.auto_approve_hours
                        and auto_total + total <= self.s.auto_approve_daily):
                    oleh = f"otomatis (Arif tidak menjawab {self.s.auto_approve_hours:g} jam)"
                    hasil = self.approvals.decide(d["ID"], True, now, oleh=oleh)
                    auto_total += total
                    self.notify(self.s.owner_number, f"🤖 PO {d['ID']} ({d['Vendor']}, {_rp(total)}) disetujui "
                                f"OTOMATIS karena belum dijawab {self.s.auto_approve_hours:g} jam.\n\n{hasil}")
                    done.append(f"auto:{d['ID']}")
                elif umur >= self.s.remind_approval_hours and self._sekali_sehari(f"setuju:{d['ID']}", now):
                    self.notify(self.s.owner_number, f"⏰ PO {d['ID']} ({d['Vendor']}, {_rp(total)}) menunggu "
                                f"persetujuan Bapak sejak {umur:.0f} jam. Balas: setuju {d['ID']} / tolak {d['ID']}")
                    done.append(f"ingat_setuju:{d['ID']}")
            if d["Status"] != APPROVED:
                continue
            # 2. barang belum datang
            batas = batas_kirim(d.get("Janji kirim", ""))
            if batas and not diterima_ok(d) and now >= batas \
                    and self._sekali_sehari(f"telat:{d['ID']}", now):
                pesan = (f"⏰ Barang PO {d['ID']} dari {d['Vendor']} dijanjikan sampai {batas:%d-%m-%Y} jam "
                         f"{batas:%H.%M} tapi belum dicatat diterima. Mohon dicek ke supplier.")
                for to in {self.s.owner_number, d.get("Nomor peminta") or self.s.owner_number, *self.s.receivers}:
                    if to in self.s.allowed_numbers:
                        self.notify(to, pesan)
                done.append(f"telat:{d['ID']}")
            # 3. nota belum dibayar
            if d.get("Nota") and not d.get("Dibayar"):
                try:
                    import json
                    waktu_nota = _waktu(json.loads(d["Nota"]).get("waktu", ""))
                except (TypeError, ValueError):
                    waktu_nota = None
                if waktu_nota and (now - waktu_nota).days >= self.s.remind_nota_days \
                        and self._sekali_sehari(f"nota:{d['ID']}", now):
                    hari = (now - waktu_nota).days
                    for to in list(self.s.finance) or [self.s.owner_number]:
                        self.notify(to, f"⏰ Nota PO {d['ID']} dari {d['Vendor']} ({_rp(total)}) belum dibayar "
                                    f"sejak {hari} hari. Setelah dibayar, kirim bukti transfer ke bot.")
                    done.append(f"nota:{d['ID']}")
        return done
