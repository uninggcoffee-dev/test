"""Pengaturan dari environment variable. Semua rahasia hanya dibaca dari env, tidak pernah dari repo."""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field


def normalize_number(raw: str) -> str:
    """Ubah nomor ke format WhatsApp (hanya angka, kode negara 62). '0812-3' -> '628123'."""
    digits = re.sub(r"\D", "", raw or "")
    if digits.startswith("0"):
        digits = "62" + digits[1:]
    return digits


@dataclass(frozen=True)
class Project:
    kode: str          # kode pendek, mis. "PBG"
    nama: str          # nama folder proyek, mis. "YTP 428 / Rumdis Purbalingga"
    folder_id: str     # ID folder "P.O YTP ..." di Google Drive
    nama_file: str     # kata di nama file PO, mis. "PURBALINGGA" untuk "PO DESEMBER PURBALINGGA 2026"
    folder_lain: tuple[str, ...] = ()  # folder P.O tambahan (mis. paket lain) yang hanya DIBACA untuk laporan


@dataclass
class Settings:
    wa_token: str
    wa_phone_number_id: str
    wa_verify_token: str
    wa_app_secret: str
    owner_number: str
    team: dict[str, str]                 # nomor -> nama
    master_sheet_id: str
    projects: list[Project]
    google_credentials: dict | None  # None = pakai akun bawaan server (Cloud Run)
    wa_api_version: str = "v21.0"
    claude_model: str = "claude-opus-5-5"
    approval_template: str = ""          # nama template WA untuk persetujuan di luar jendela 24 jam
    template_lang: str = "id"
    db_path: str = "agent.db"
    timezone: str = "Asia/Jakarta"
    batas_penawaran: int = 5_000_000
    finance: dict[str, str] = field(default_factory=dict)    # nomor -> nama bagian keuangan (mis. Ica)
    receivers: dict[str, str] = field(default_factory=dict)  # nomor -> nama penerima barang (mis. Alvin)
    suppliers: dict[str, str] = field(default_factory=dict)  # nomor -> nama supplier baku (didaftarkan Arif)
    rfq_template: str = ""               # template WA untuk pesan pertama tanya harga ke supplier
    max_putaran_tawar: int = 2
    auto_approve_max: int = 2_000_000      # PO sampai nilai ini boleh lolos otomatis (keputusan Arif 2026-12-01)
    auto_approve_hours: float = 4          # ... bila Arif tidak menjawab selama ini
    auto_approve_daily: int = 5_000_000    # total PO otomatis per hari
    remind_approval_hours: float = 2
    remind_nota_days: int = 3
    extra: dict = field(default_factory=dict)

    @property
    def allowed_numbers(self) -> set[str]:
        """Nomor internal (pemilik + tim + keuangan). Supplier tidak termasuk."""
        return set(self.team) | set(self.finance) | set(self.receivers) | {self.owner_number}

    def supplier_number(self, nama: str) -> str:
        q = (nama or "").strip().lower()
        for num, n in self.suppliers.items():
            if n.strip().lower() == q:
                return num
        return ""

    def project(self, kode_or_name: str) -> Project | None:
        q = (kode_or_name or "").strip().lower()
        for p in self.projects:
            if q in (p.kode.lower(), p.nama.lower(), p.nama_file.lower()):
                return p
        for p in self.projects:
            if q and (q in p.nama.lower() or q in p.nama_file.lower()):
                return p
        return None


def _parse_team(raw: str) -> dict[str, str]:
    """Format: '62812xxx:Budi (mandor Polman),62813yyy:Sari'. Dipakai juga untuk nomor supplier."""
    team: dict[str, str] = {}
    for part in filter(None, (s.strip() for s in (raw or "").split(","))):
        num, _, name = part.partition(":")
        team[normalize_number(num)] = name.strip() or num.strip()
    return team


def _load_credentials(raw: str) -> dict | None:
    """JSON atau path file kunci. Kosong = pakai akun layanan bawaan server (tanpa file kunci)."""
    raw = (raw or "").strip()
    if not raw:
        return None
    if raw.startswith("{"):
        return json.loads(raw)
    with open(raw, encoding="utf-8") as f:
        return json.load(f)


def load_settings(env: dict | None = None) -> Settings:
    env = dict(os.environ if env is None else env)

    def need(key: str) -> str:
        val = env.get(key, "").strip()
        if not val:
            raise RuntimeError(f"Environment variable {key} belum diisi")
        return val

    projects = [Project(**{**p, "folder_lain": tuple(p.get("folder_lain") or ())})
                for p in json.loads(need("PROJECTS_JSON"))]
    owner = normalize_number(need("OWNER_NUMBER"))
    return Settings(
        wa_token=need("WA_TOKEN"),
        wa_phone_number_id=need("WA_PHONE_NUMBER_ID"),
        wa_verify_token=need("WA_VERIFY_TOKEN"),
        wa_app_secret=need("WA_APP_SECRET"),
        owner_number=owner,
        team=_parse_team(env.get("TEAM_NUMBERS", "")),
        master_sheet_id=need("MASTER_SHEET_ID"),
        projects=projects,
        google_credentials=_load_credentials(env.get("GOOGLE_SERVICE_ACCOUNT_JSON", "")),
        wa_api_version=env.get("WA_API_VERSION", "v21.0"),
        claude_model=env.get("CLAUDE_MODEL", "claude-opus-5-5"),
        approval_template=env.get("APPROVAL_TEMPLATE", ""),
        template_lang=env.get("TEMPLATE_LANG", "id"),
        db_path=env.get("DB_PATH", "agent.db"),
        timezone=env.get("TZ_NAME", "Asia/Jakarta"),
        batas_penawaran=int(env.get("BATAS_PENAWARAN", "5000000")),
        suppliers=_parse_team(env.get("SUPPLIER_NUMBERS", "")),
        finance=_parse_team(env.get("FINANCE_NUMBERS", "")),
        receivers=_parse_team(env.get("RECEIVER_NUMBERS", "")),
        rfq_template=env.get("RFQ_TEMPLATE", ""),
        max_putaran_tawar=int(env.get("MAX_PUTARAN_TAWAR", "2")),
        auto_approve_max=int(env.get("AUTO_APPROVE_MAX", "2000000")),
        auto_approve_hours=float(env.get("AUTO_APPROVE_HOURS", "4")),
        auto_approve_daily=int(env.get("AUTO_APPROVE_DAILY", "5000000")),
        remind_approval_hours=float(env.get("REMIND_APPROVAL_HOURS", "2")),
        remind_nota_days=int(env.get("REMIND_NOTA_DAYS", "3")),
    )
