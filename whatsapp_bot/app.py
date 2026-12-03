"""Server webhook WhatsApp Cloud API -> agent purchasing.

Jalankan: uvicorn whatsapp_bot.app:app --host 0.0.0.0 --port 8080
"""
from __future__ import annotations

import json
import re
import logging
import threading
from collections import defaultdict
from contextlib import asynccontextmanager
from datetime import datetime
from zoneinfo import ZoneInfo

from fastapi import BackgroundTasks, FastAPI, Request, Response

from .agent import Context, PurchasingAgent
from .approval import Approvals, parse_decision
from .config import load_settings, normalize_number
from .sheets import Sheets
from .store import Store
from .jadwal import Jadwal
from .laporan import Laporan
from .nota import NotaReader
from .payments import Payments, parse_condition_button, parse_pay_button, parse_receive_button
from .supplier import SupplierAgent, SupplierCtx, SupplierDesk
from .wa import WhatsApp, extract_messages, verify_signature

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("whatsapp_bot")

SUPPORTED = {"text", "image", "interactive", "button"}


class Bot:
    def __init__(self, settings=None, sheets=None, wa=None, agent=None, store=None, supplier_agent=None):
        self.s = settings or load_settings()
        self.wa = wa or WhatsApp(self.s.wa_token, self.s.wa_phone_number_id, self.s.allowed_numbers,
                                 self.s.wa_api_version, suppliers=getattr(self.s, "suppliers", {}))
        self.sheets = sheets or Sheets(self.s)
        self.store = store or Store(self.s.db_path)
        self._env_suppliers = dict(getattr(self.s, "suppliers", {}) or {})
        self.desk = SupplierDesk(self.s, self.sheets, self.wa, self.store, self.notify_internal)
        self.approvals = Approvals(self.s, self.sheets, self.wa, self.store)
        self.payments = Payments(self.s, self.sheets, self.wa, self.store, self.notify_internal,
                                 reader=NotaReader(self.s) if agent is None else None)
        self.laporan = Laporan(self.s, self.sheets) if agent is None else None
        self.jadwal = Jadwal(self.s, self.sheets, self.approvals, self.store, self.notify_internal, self.laporan)
        self.agent = agent or PurchasingAgent(self.s, self.sheets, self.approvals.notify, desk=self.desk)
        self.supplier_agent = supplier_agent or (SupplierAgent(self.s, self.desk) if agent is None else None)
        self.locks: dict[str, threading.Lock] = defaultdict(threading.Lock)
        self.tz = ZoneInfo(self.s.timezone)

    def notify_internal(self, to: str, text: str) -> None:
        """Kabari pemilik/tim. Gagal (mis. di luar jendela 24 jam) tidak menghentikan proses."""
        try:
            self.wa.send_text(to, text)
        except Exception:
            log.warning("Gagal mengabari %s", to, exc_info=True)

    def refresh_suppliers(self) -> None:
        """Gabungkan nomor supplier dari SUPPLIER_NUMBERS dan kolom Kontak WA di master (cache 5 menit)."""
        if not hasattr(self.sheets, "nomor_supplier"):
            return
        try:
            dari_sheet = self.sheets.nomor_supplier()
        except Exception:
            log.warning("Gagal membaca Kontak WA supplier", exc_info=True)
            return
        merged = {n: v for n, v in dari_sheet.items() if n not in self.s.allowed_numbers}
        merged.update(self._env_suppliers)
        self.s.suppliers.clear()
        self.s.suppliers.update(merged)
        if hasattr(self.wa, "suppliers"):
            self.wa.suppliers = set(merged) - self.s.allowed_numbers

    def handle(self, msg: dict) -> None:
        self.refresh_suppliers()
        sender = normalize_number(msg.get("from", ""))
        suppliers = getattr(self.s, "suppliers", {})
        if sender not in self.s.allowed_numbers and sender not in suppliers:
            log.warning("Pesan dari nomor tidak terdaftar %s diabaikan", sender)
            return
        with self.locks[sender]:
            try:
                if sender in self.s.allowed_numbers:
                    self._handle(sender, msg)
                else:
                    self._handle_supplier(sender, msg)
            except Exception:
                log.exception("Gagal memproses pesan %s", msg.get("id"))
                try:
                    self.wa.send_text(sender, "Maaf, ada gangguan saat memproses pesanmu. Coba kirim ulang sebentar lagi.")
                except Exception:
                    log.exception("Gagal mengirim pesan error")

    def _handle(self, sender: str, msg: dict) -> None:
        self.wa.mark_read(msg["id"])
        now = datetime.now(self.tz).replace(tzinfo=None)
        is_owner = sender == self.s.owner_number
        if is_owner:
            self.approvals.flush_pending()
            decision = parse_decision(msg.get("button_id"), msg.get("text", ""))
            if decision:
                approve, draf_id = decision
                self.wa.send_text(sender, self.approvals.decide(draf_id, approve, now))
                return
        is_receiver = sender in getattr(self.s, "receivers", {})
        if is_owner or is_receiver:
            text = msg.get("text", "")
            cond = parse_condition_button(msg.get("button_id"))
            if cond:
                self.wa.send_text(sender, self.payments.tandai_diterima(sender, cond[1].upper(), now, cond[0]))
                return
            rid = parse_receive_button(msg.get("button_id"))
            m = re.match(r"^\s*terima\s+([A-Za-z0-9]+-\d{6}-\d+)\s*$", text, re.I)
            if m and is_owner:  # Arif: langsung tandai diterima sesuai (juga untuk menyelesaikan masalah)
                self.wa.send_text(sender, self.payments.tandai_diterima(sender, m.group(1).upper(), now))
                return
            if rid or m:
                reply = self.payments.tanya_kondisi(sender, (rid or m.group(1)).upper())
                if reply:
                    self.wa.send_text(sender, reply)
                return
            if is_receiver and not msg.get("media") and not msg.get("button_id"):
                reply = self.payments.catatan_masalah(sender, text, now)
                if reply:
                    self.wa.send_text(sender, reply)
                    return
            if is_receiver and (msg.get("media") or re.match(
                    r"^\s*(terima|diterima|barang (sudah )?(datang|sampai|masuk|diterima))\b", text, re.I)):
                reply = self.payments.minta_pilih_terima(sender)
                if reply:
                    self.wa.send_text(sender, reply)
                return
        is_finance = sender in getattr(self.s, "finance", {})
        if is_owner or is_finance:
            text = msg.get("text", "")
            pay_id = parse_pay_button(msg.get("button_id"))
            m = re.match(r"^\s*bayar\s+([A-Za-z0-9]+-\d{6}-\d+)\s*$", text, re.I)
            if pay_id or (m and not msg.get("media")):
                self.wa.send_text(sender, self.payments.tandai_lunas(sender, (pay_id or m.group(1)).upper(), now))
                return
            if msg.get("media") and (is_finance or re.match(r"^\s*bayar\b", text, re.I)):
                reply = self.payments.bukti_dari_finance(sender, msg, now)
                if reply:
                    self.wa.send_text(sender, reply)
                return
        if msg.get("type") not in SUPPORTED:
            self.wa.send_text(sender, "Maaf, saat ini aku hanya bisa membaca pesan teks dan foto. Tolong ketik pesannya ya.")
            return
        image = self.wa.download_media(msg["image_id"]) if msg.get("image_id") else None
        name = "Arif" if is_owner else (self.s.team.get(sender) or msg.get("name") or sender)
        ctx = Context(sender=sender, sender_name=name, is_owner=is_owner, now=now)
        text = msg.get("text", "")
        answer = self.agent.reply(ctx, self.store.history(sender), text, image)
        self.store.add(sender, "user", ("[foto] " if image else "") + text)
        self.store.add(sender, "assistant", answer)
        self.wa.send_text(sender, answer)

    def _handle_supplier(self, sender: str, msg: dict) -> None:
        """Pesan dari supplier terdaftar: tidak pernah lewat jalur persetujuan, hanya agent supplier yang terbatas."""
        self.wa.mark_read(msg["id"])
        now = datetime.now(self.tz).replace(tzinfo=None)
        name = self.s.suppliers[sender]
        text = msg.get("text", "")
        if msg.get("media"):  # nota (foto/PDF): jalur tanpa AI ke bagian keuangan
            self.store.add(sender, "user", f"[nota {msg['media']['kind']}] {text}".strip())
            if not self.payments._unpaid(name) and self.desk.open_for(sender):
                reply = self.payments.gambar_penawaran(name, msg)
            else:
                reply = self.payments.nota_dari_supplier(sender, name, msg, now)
            self.wa.send_supplier_text(sender, reply)
            return
        if msg.get("type") not in ("text", "interactive", "button"):
            text = (text + " ").strip() + f"[supplier mengirim {msg.get('type')}, tidak bisa dibaca bot]"
            self.notify_internal(self.s.owner_number,
                                 f"Supplier {name} mengirim {msg.get('type')} ke nomor bot. Mohon cek manual.")
        history = self.store.history(sender)
        self.store.add(sender, "user", text)
        if self.supplier_agent is None:
            return
        answer = self.supplier_agent.reply(SupplierCtx(sender, name, now), history, text)
        if answer:
            self.wa.send_supplier_text(sender, answer)
            self.store.add(sender, "assistant", answer)


_stop = threading.Event()


@asynccontextmanager
async def _lifespan(_app):
    threading.Thread(target=_loop_jadwal, args=(_stop,), daemon=True, name="jadwal").start()
    yield
    _stop.set()


app = FastAPI(title="Agent Purchasing WhatsApp", lifespan=_lifespan)
_bot: Bot | None = None


def bot() -> Bot:
    global _bot
    if _bot is None:
        _bot = Bot()
    return _bot


def _loop_jadwal(stop: threading.Event, interval: int = 900) -> None:
    """Jalankan pengingat & persetujuan otomatis tiap 15 menit."""
    while not stop.wait(interval):
        try:
            b = bot()
            b.jadwal.tick(datetime.now(b.tz).replace(tzinfo=None))
        except Exception:
            log.exception("Jadwal gagal")


@app.get("/")
def health() -> dict:
    return {"ok": True}


@app.get("/webhook")
def verify(request: Request) -> Response:
    q = request.query_params
    if q.get("hub.mode") == "subscribe" and q.get("hub.verify_token") == bot().s.wa_verify_token:
        return Response(q.get("hub.challenge", ""), media_type="text/plain")
    return Response("forbidden", status_code=403)


@app.post("/webhook")
async def receive(request: Request, tasks: BackgroundTasks) -> Response:
    body = await request.body()
    b = bot()
    if not verify_signature(b.s.wa_app_secret, body, request.headers.get("x-hub-signature-256")):
        return Response("invalid signature", status_code=401)
    payload = json.loads(body or b"{}")
    for msg in extract_messages(payload):
        if msg.get("id") and b.store.first_time(msg["id"]):
            tasks.add_task(b.handle, msg)
    return Response("ok")
