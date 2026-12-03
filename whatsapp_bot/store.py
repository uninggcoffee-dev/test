"""Penyimpanan kecil (SQLite): pesan yang sudah diproses dan riwayat chat singkat per nomor.

Data penting (permintaan, PO, draf) tetap di Google Sheets; file ini boleh hilang saat server di-restart.
"""
from __future__ import annotations

import sqlite3
import threading
import time


class Store:
    def __init__(self, path: str):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.lock = threading.Lock()
        with self.lock:
            self.db.execute("CREATE TABLE IF NOT EXISTS processed (id TEXT PRIMARY KEY, ts REAL)")
            self.db.execute("CREATE TABLE IF NOT EXISTS history (sender TEXT, role TEXT, content TEXT, ts REAL)")
            self.db.execute("CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT, ts REAL)")
            self.db.commit()

    def first_time(self, message_id: str) -> bool:
        """True jika pesan ini belum pernah diproses (Meta kadang mengirim webhook yang sama dua kali)."""
        with self.lock:
            try:
                self.db.execute("INSERT INTO processed VALUES (?, ?)", (message_id, time.time()))
                self.db.commit()
                return True
            except sqlite3.IntegrityError:
                return False

    def add(self, sender: str, role: str, content: str) -> None:
        with self.lock:
            self.db.execute("INSERT INTO history VALUES (?, ?, ?, ?)", (sender, role, content, time.time()))
            self.db.commit()

    def put(self, key: str, value: str) -> None:
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO kv VALUES (?, ?, ?)", (key, value, time.time()))
            self.db.commit()

    def get(self, key: str, max_age: float = 86400) -> str | None:
        with self.lock:
            row = self.db.execute("SELECT v, ts FROM kv WHERE k=?", (key,)).fetchone()
        return row[0] if row and time.time() - row[1] < max_age else None

    def last_user_ts(self, sender: str) -> float:
        """Waktu pesan terakhir DARI nomor ini (untuk jendela layanan 24 jam WhatsApp). 0 kalau belum pernah."""
        with self.lock:
            row = self.db.execute("SELECT MAX(ts) FROM history WHERE sender=? AND role='user'", (sender,)).fetchone()
        return float(row[0] or 0)

    def history(self, sender: str, limit: int = 20, max_age_days: int = 7) -> list[dict]:
        cutoff = time.time() - max_age_days * 86400
        with self.lock:
            rows = self.db.execute(
                "SELECT role, content FROM history WHERE sender=? AND ts>? ORDER BY ts DESC LIMIT ?",
                (sender, cutoff, limit)).fetchall()
        msgs: list[dict] = []
        for role, content in reversed(rows):
            if msgs and msgs[-1]["role"] == role:
                msgs[-1]["content"] += "\n" + content
            else:
                msgs.append({"role": role, "content": content})
        while msgs and msgs[0]["role"] != "user":
            msgs.pop(0)
        if msgs and msgs[-1]["role"] == "user":  # pesan user yang belum terjawab: digabung ke pesan berikutnya
            msgs.pop()
        return msgs
