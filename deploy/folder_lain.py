"""Tambahkan folder P.O tambahan (hanya dibaca untuk laporan) ke PROJECTS_JSON di deploy/config.env.

Pakai:  python3 deploy/folder_lain.py <ID_FOLDER> [KODE_PROYEK]
Tanpa KODE_PROYEK, folder ditambahkan ke proyek pertama.
"""
import json
import re
import sys
from pathlib import Path

path = Path(__file__).with_name("config.env")
folder, kode = sys.argv[1], (sys.argv[2] if len(sys.argv) > 2 else None)
text = path.read_text()
m = re.search(r"^PROJECTS_JSON='(.*)'$", text, re.M)
if not m:
    sys.exit("PROJECTS_JSON tidak ditemukan di config.env")
projects = json.loads(m.group(1))
target = next((p for p in projects if kode is None or p["kode"] == kode), None)
if target is None:
    sys.exit(f"Proyek {kode} tidak ada. Pilihan: {[p['kode'] for p in projects]}")
lain = target.setdefault("folder_lain", [])
if folder not in lain:
    lain.append(folder)
path.write_text(text[:m.start(1)] + json.dumps(projects, ensure_ascii=False) + text[m.end(1):])
print("OK", target["kode"], target["folder_lain"])
