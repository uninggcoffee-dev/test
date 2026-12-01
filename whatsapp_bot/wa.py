"""Klien WhatsApp Cloud API (Meta) + parsing webhook.

Aturan keamanan: pesan biasa HANYA boleh dikirim ke nomor tim dan nomor pemilik. Pesan ke supplier hanya lewat
`send_supplier_*`, dan hanya ke nomor supplier yang didaftarkan Arif (SUPPLIER_NUMBERS). Nomor lain selalu ditolak.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import re
from typing import Iterable, Iterator

import httpx

log = logging.getLogger(__name__)

REENGAGEMENT_ERROR = 131047  # di luar jendela 24 jam -> harus pakai template


def template_param(text: str, limit: int = 900) -> str:
    """Parameter template WA tidak boleh berisi baris baru/tab atau lebih dari 4 spasi berturut-turut."""
    text = re.sub(r"[\r\n\t]+", "; ", str(text or "-"))
    text = re.sub(r" {2,}", " ", text).strip() or "-"
    return text[:limit]


class NotAllowedRecipient(Exception):
    pass


class WhatsAppError(Exception):
    def __init__(self, status: int, data: dict):
        self.status = status
        self.data = data
        err = (data or {}).get("error", {})
        self.code = err.get("code")
        super().__init__(f"WhatsApp API {status}: {err.get('message') or data}")


def verify_signature(app_secret: str, body: bytes, header: str | None) -> bool:
    """Cek header X-Hub-Signature-256 supaya hanya Meta yang bisa memanggil webhook."""
    if not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.removeprefix("sha256="))


def extract_messages(payload: dict) -> Iterator[dict]:
    """Ambil pesan masuk dari payload webhook. Status pengiriman (sent/read) diabaikan."""
    for entry in payload.get("entry", []) or []:
        for change in entry.get("changes", []) or []:
            value = change.get("value", {}) or {}
            names = {c.get("wa_id"): (c.get("profile") or {}).get("name", "") for c in value.get("contacts", []) or []}
            for m in value.get("messages", []) or []:
                msg = {
                    "id": m.get("id"),
                    "from": m.get("from"),
                    "name": names.get(m.get("from"), ""),
                    "type": m.get("type"),
                    "timestamp": m.get("timestamp"),
                    "text": "",
                    "image_id": None,
                    "button_id": None,
                    "media": None,  # {"id", "kind", "mime", "filename"} untuk foto/dokumen
                }
                t = m.get("type")
                if t == "text":
                    msg["text"] = (m.get("text") or {}).get("body", "")
                elif t == "image":
                    img = m.get("image") or {}
                    msg["image_id"] = img.get("id")
                    msg["text"] = img.get("caption", "")
                    msg["media"] = {"id": img.get("id"), "kind": "image", "mime": img.get("mime_type", "image/jpeg"),
                                    "filename": ""}
                elif t == "document":
                    doc = m.get("document") or {}
                    msg["text"] = doc.get("caption", "")
                    msg["media"] = {"id": doc.get("id"), "kind": "document",
                                    "mime": doc.get("mime_type", "application/pdf"),
                                    "filename": doc.get("filename", "nota")}
                elif t == "interactive":
                    inter = m.get("interactive") or {}
                    reply = inter.get("button_reply") or inter.get("list_reply") or {}
                    msg["button_id"] = reply.get("id")
                    msg["text"] = reply.get("title", "")
                elif t == "button":  # balasan tombol template
                    b = m.get("button") or {}
                    msg["button_id"] = b.get("payload")
                    msg["text"] = b.get("text", "")
                yield msg


class WhatsApp:
    def __init__(self, token: str, phone_number_id: str, allowed: Iterable[str], api_version: str = "v21.0",
                 http: httpx.Client | None = None, suppliers: Iterable[str] = ()):
        self.base = f"https://graph.facebook.com/{api_version}"
        self.phone_number_id = phone_number_id
        self.allowed = set(allowed)
        self.suppliers = set(suppliers) - self.allowed
        self.http = http or httpx.Client(timeout=30, headers={"Authorization": f"Bearer {token}"})

    def _guard(self, to: str) -> None:
        if to not in self.allowed:
            raise NotAllowedRecipient(f"Nomor {to} bukan nomor tim/pemilik; agent tidak boleh mengirim pesan ke sana")

    def _post(self, payload: dict) -> dict:
        r = self.http.post(f"{self.base}/{self.phone_number_id}/messages", json=payload)
        data = r.json() if r.content else {}
        if r.status_code >= 400:
            raise WhatsAppError(r.status_code, data)
        return data

    def _guard_supplier(self, to: str) -> None:
        if to not in self.suppliers:
            raise NotAllowedRecipient(f"Nomor {to} bukan supplier terdaftar; agent tidak boleh mengirim pesan ke sana")

    def send_supplier_text(self, to: str, body: str) -> None:
        self._guard_supplier(to)
        self._send_text(to, body)

    def send_supplier_template(self, to: str, name: str, lang: str, params: list[str]) -> None:
        self._guard_supplier(to)
        self._send_template(to, name, lang, params)

    def send_text(self, to: str, body: str) -> None:
        self._guard(to)
        self._send_text(to, body)

    def _send_text(self, to: str, body: str) -> None:
        # Batas WA 4096 karakter per pesan: pecah bila perlu.
        chunks = [body[i:i + 4000] for i in range(0, len(body), 4000)] or [""]
        for chunk in chunks:
            self._post({"messaging_product": "whatsapp", "to": to, "type": "text",
                        "text": {"body": chunk, "preview_url": False}})

    def send_buttons(self, to: str, body: str, buttons: list[tuple[str, str]]) -> None:
        self._guard(to)
        self._post({
            "messaging_product": "whatsapp", "to": to, "type": "interactive",
            "interactive": {
                "type": "button",
                "body": {"text": body[:1024]},
                "action": {"buttons": [{"type": "reply", "reply": {"id": bid, "title": title[:20]}}
                                       for bid, title in buttons[:3]]},
            },
        })

    def send_template(self, to: str, name: str, lang: str, params: list[str]) -> None:
        self._guard(to)
        self._send_template(to, name, lang, params)

    def _send_template(self, to: str, name: str, lang: str, params: list[str]) -> None:
        self._post({
            "messaging_product": "whatsapp", "to": to, "type": "template",
            "template": {"name": name, "language": {"code": lang},
                         "components": [{"type": "body",
                                         "parameters": [{"type": "text", "text": template_param(p)} for p in params]}]},
        })

    def upload_media(self, data: bytes, mime: str, filename: str = "file") -> str:
        r = self.http.post(f"{self.base}/{self.phone_number_id}/media",
                           data={"messaging_product": "whatsapp", "type": mime},
                           files={"file": (filename or "file", data, mime)})
        out = r.json() if r.content else {}
        if r.status_code >= 400:
            raise WhatsAppError(r.status_code, out)
        return out["id"]

    def _send_media(self, to: str, kind: str, media_id: str, caption: str = "", filename: str = "") -> None:
        body: dict = {"id": media_id}
        if caption:
            body["caption"] = caption[:1000]
        if kind == "document":
            body["filename"] = filename or "nota.pdf"
        self._post({"messaging_product": "whatsapp", "to": to, "type": kind, kind: body})

    def send_media(self, to: str, kind: str, media_id: str, caption: str = "", filename: str = "") -> None:
        self._guard(to)
        self._send_media(to, kind, media_id, caption, filename)

    def send_supplier_media(self, to: str, kind: str, media_id: str, caption: str = "", filename: str = "") -> None:
        self._guard_supplier(to)
        self._send_media(to, kind, media_id, caption, filename)

    def mark_read(self, message_id: str) -> None:
        try:
            self._post({"messaging_product": "whatsapp", "status": "read", "message_id": message_id})
        except Exception:  # tidak penting
            log.debug("mark_read gagal", exc_info=True)

    def download_media(self, media_id: str) -> tuple[bytes, str]:
        meta = self.http.get(f"{self.base}/{media_id}")
        meta.raise_for_status()
        info = meta.json()
        file = self.http.get(info["url"])
        file.raise_for_status()
        return file.content, info.get("mime_type", "image/jpeg")
