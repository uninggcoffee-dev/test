import hashlib
import hmac
from datetime import date, datetime

import pytest

from whatsapp_bot.approval import Approvals, approval_body, parse_decision, wa_link
from whatsapp_bot.config import Project, normalize_number, _parse_team
from whatsapp_bot.sheets import PENDING, header_map, pick_po_file, plan_detail_write, plan_rekap_write
from whatsapp_bot.store import Store
from whatsapp_bot.wa import NotAllowedRecipient, WhatsApp, extract_messages, verify_signature

PBG = Project("PBG", "YTP 428 / Rumdis Purbalingga", "f1", "PURBALINGGA")
P3 = Project("P3", "YTP 917/Polman (Paket 3)", "f2", "POLMAN PAKET 3")


def test_normalize_number():
    assert normalize_number("0812-3456 789") == "628123456789"
    assert normalize_number("+62 812 345") == "62812345"
    assert _parse_team("0812111:Budi, 62813:Sari") == {"62812111": "Budi", "62813": "Sari"}


def test_signature():
    body = b'{"a":1}'
    sig = "sha256=" + hmac.new(b"secret", body, hashlib.sha256).hexdigest()
    assert verify_signature("secret", body, sig)
    assert not verify_signature("secret", body + b" ", sig)
    assert not verify_signature("secret", body, None)


def test_extract_messages():
    payload = {"entry": [{"changes": [{"value": {
        "contacts": [{"wa_id": "62812", "profile": {"name": "Budi"}}],
        "messages": [
            {"id": "m1", "from": "62812", "type": "text", "text": {"body": "butuh semen"}},
            {"id": "m2", "from": "62812", "type": "interactive",
             "interactive": {"type": "button_reply", "button_reply": {"id": "ok:PBG-202612-3", "title": "Setuju"}}},
            {"id": "m3", "from": "62812", "type": "image", "image": {"id": "img1", "caption": "nota"}},
        ]}}]}]}
    msgs = list(extract_messages(payload))
    assert [m["text"] for m in msgs] == ["butuh semen", "Setuju", "nota"]
    assert msgs[1]["button_id"] == "ok:PBG-202612-3" and msgs[2]["image_id"] == "img1"
    assert msgs[0]["name"] == "Budi"
    assert list(extract_messages({"entry": [{"changes": [{"value": {"statuses": [{}]}}]}]})) == []


def test_never_message_outside_team():
    wa = WhatsApp("t", "p", allowed={"62812"}, http=object())
    with pytest.raises(NotAllowedRecipient):
        wa.send_text("62899", "halo supplier")


def test_parse_decision():
    assert parse_decision("ok:PBG-202612-3", "Setuju") == (True, "PBG-202612-3")
    assert parse_decision("no:P3-202612-12", "Tolak") == (False, "P3-202612-12")
    assert parse_decision(None, "setuju pbg-202612-3") == (True, "PBG-202612-3")
    assert parse_decision(None, "tolak POLMAN-202612-7") == (False, "POLMAN-202612-7")
    assert parse_decision(None, "setuju aja deh") is None
    assert parse_decision(None, "tolong setujui PBG-202612-3") is None


def test_pick_po_file():
    files = [
        {"id": "a", "name": "PO NOVEMBER PURBALINGGA 2026", "modifiedTime": "2026-11-27"},
        {"id": "b", "name": "PO DESEMBER PURBALINGGA 2026", "modifiedTime": "2026-12-02"},
        {"id": "c", "name": "PO DES PURBALINGGA 2026 - REVISI", "modifiedTime": "2026-12-01"},
        {"id": "d", "name": "Catatan Desember 2026", "modifiedTime": "2026-12-03"},
    ]
    assert pick_po_file(files, PBG, date(2026, 12, 5))["id"] == "c"
    assert pick_po_file(files, PBG, date(2026, 11, 5))["id"] == "a"
    assert pick_po_file(files, PBG, date(2027, 1, 5)) is None
    assert pick_po_file([{"id": "x", "name": "PO November POLMAN (Paket 3) 2026"}], P3, date(2026, 11, 1))["id"] == "x"
    assert pick_po_file([{"id": "y", "name": "PO OCT POLMAN 2026 - REVISI"}],
                        Project("POLMAN", "x", "f", "POLMAN"), date(2026, 10, 1))["id"] == "y"


REKAP_HEAD = ["No", "Tanggal", "Nama Vendor", "Total P.O", "Sudah Selesai", "Keterangan"]


def test_rekap_fills_prefilled_row_and_keeps_formula():
    values = [REKAP_HEAD, ["16", "26/11/26", "TB Fajar", " Rp 1.685.000 ", "Sudah Selesai"],
              ["17", "", "", " Rp - "], ["18", "", "", " Rp - "]]
    formulas = [REKAP_HEAD, ["16", "46352", "TB Fajar", "1685000", "Sudah Selesai"],
                ["17", "", "", "='17'!G25"], ["18", "", "", "='18'!G25"]]
    plan = plan_rekap_write(values, formulas, "01-12-26", "TB Fajar", 500000, PENDING, "ket")
    assert (plan.row, plan.no, plan.insert) == (2, 17, False)
    cols = dict(plan.updates)
    assert cols[1] == "01-12-26" and cols[2] == "TB Fajar" and cols[4] == PENDING and cols[5] == "ket"
    assert 3 not in cols  # rumus total tidak ditimpa


def test_rekap_inserts_before_total_row():
    values = [["No", "Tanggal", "Nama Vendor", "Total P.O", "Status"], ["1", "02-11-26", "Shopee", "600000", "Sudah Selesai"],
              ["TOTAL", "", "", "600000"]]
    plan = plan_rekap_write(values, values, "03-12-26", "UD Berkah", 160000, PENDING, "")
    assert (plan.row, plan.no, plan.insert) == (2, 2, True)
    assert dict(plan.updates)[3] == 160000 and dict(plan.updates)[0] == 2


def test_detail_per_po_tab():
    head = ["NO.", "URAIAN ", "SATUAN", "VOLUME", "KETERANGAN", "HARGA", "TOTAL"]
    values = [head] + [[""] * 7 for _ in range(23)] + [["TOTAL", "", "", "", "", "", "0"]]
    formulas = [head] + [["", "", "", "", "", "", f"=F{r}*D{r}"] for r in range(2, 25)] + [["TOTAL"]]
    items = [{"uraian": "Semen 50kg", "satuan": "sak", "volume": 100, "harga": 51000},
             {"uraian": "Besi D10", "satuan": "batang", "volume": 20, "harga": 85000}]
    cells = plan_detail_write(values, formulas, items, "TB Fajar", "01-12-26", 17, start_after_last=False)
    got = {(r, c): v for r, c, v in cells}
    assert got[(1, 1)] == "Semen 50kg" and got[(2, 0)] == 2 and got[(1, 4)] == "TB Fajar"
    assert (1, 6) not in got  # rumus TOTAL dibiarkan


def test_detail_monthly_tab_with_vendor_column():
    head = ["NO.", "URAIAN ", "SATUAN", "VOLUME", "NAMA VENDOR", "KETERANGAN", "HARGA", "TOTAL", "Tanggal"]
    values = [head, ["1", "Sewa Drone", "", "", "Drone Kuy", "", "600000", "600000", "02-11-26"]]
    items = [{"uraian": "Bambu", "satuan": "btg", "volume": 10, "harga": 17000, "keterangan": "bambu 10"}]
    cells = {(r, c): v for r, c, v in plan_detail_write(values, values, items, "WR. Rizky", "03-12-26", 30, True)}
    assert cells[(2, 0)] == 30 and cells[(2, 4)] == "WR. Rizky" and cells[(2, 5)] == "bambu 10"
    assert cells[(2, 7)] == 170000 and cells[(2, 8)] == "03-12-26"


def test_header_map_variants():
    hm = header_map(["No", "Tanggal", "Nama Vendor", "Total P.O", "Status", "Keterangan Perapian (27-11-2026)"])
    assert hm == {"no": 0, "tanggal": 1, "vendor": 2, "total": 3, "status": 4, "keterangan": 5}


def test_store_history(tmp_path):
    s = Store(str(tmp_path / "a.db"))
    assert s.first_time("m1") and not s.first_time("m1")
    s.add("62812", "user", "halo")
    s.add("62812", "assistant", "hai")
    s.add("62812", "user", "pesan belum terjawab")
    assert s.history("62812") == [{"role": "user", "content": "halo"}, {"role": "assistant", "content": "hai"}]


class FakeSheets:
    def __init__(self, draf):
        self.draf = draf
        self.status_calls = []

    def ambil_draf(self, i):
        return self.draf if self.draf["ID"] == i else None

    def update_status_po(self, file_id, no, status, catatan):
        self.status_calls.append((file_id, no, status))

    def ubah_draf(self, i, **f):
        self.draf.update(f)

    def kontak_supplier(self, nama):
        return "0812-999"

    def daftar_draf(self, status):
        return [self.draf] if self.draf["Status"] == status else []


class FakeWA:
    def __init__(self):
        self.sent = []

    def send_text(self, to, body):
        self.sent.append((to, body))

    def send_buttons(self, to, body, buttons):
        self.sent.append((to, body, buttons))


class S:
    owner_number = "62811"
    allowed_numbers = {"62811", "62812"}
    approval_template = ""
    template_lang = "id"


def _draf():
    return {"ID": "PBG-202612-3", "Proyek": "Rumdis", "Vendor": "UD Berkah", "Total": "160000", "No PO": "3",
            "File ID": "file", "File PO": "PO DESEMBER", "Rincian": '[{"uraian":"Paku","volume":2,"satuan":"kg","harga":80000}]',
            "Status": PENDING, "Nomor peminta": "62812", "Draf pesan supplier": "Pak, pesan paku 2 kg", "Notif terkirim": ""}


def test_approve_flow_gives_owner_supplier_draft_and_never_messages_supplier():
    sh, wa = FakeSheets(_draf()), FakeWA()
    out = Approvals(S, sh, wa).decide("PBG-202612-3", True, datetime(2026, 12, 1, 9))
    assert sh.status_calls == [("file", 3, "Sedang Proses")] and sh.draf["Status"] == "Disetujui"
    assert "https://wa.me/62812999?text=" in out
    assert [m[0] for m in wa.sent] == ["62812"]  # hanya peminta yang dikabari, bukan supplier
    again = Approvals(S, sh, wa).decide("PBG-202612-3", False, datetime(2026, 12, 1, 9))
    assert "sudah diputuskan" in again


def test_notify_sends_buttons_to_owner():
    sh, wa = FakeSheets(_draf()), FakeWA()
    Approvals(S, sh, wa).notify(sh.draf)
    to, body, buttons = wa.sent[0]
    assert to == "62811" and buttons[0][0] == "ok:PBG-202612-3" and "Total: Rp 160.000" in body
    assert sh.draf["Notif terkirim"] == "ya"
    assert "Paku" in approval_body(sh.draf)
    assert wa_link("", "x") == ""


def test_tools_schema_builds():
    from whatsapp_bot.agent import Context, PurchasingAgent

    class Cfg:
        projects = [PBG]
        batas_penawaran = 5_000_000
        claude_model = "claude-opus-5-5"

        def project(self, q):
            return PBG

    agent = PurchasingAgent(Cfg(), sheets=None, notify_owner=lambda d: "", client=object())
    tools = agent.tools(Context("62812", "Budi", False, datetime(2026, 12, 1)))
    names = [t.to_dict()["name"] for t in tools]
    assert names == ["cari_barang", "cari_supplier", "catat_permintaan", "ajukan_po", "status_po", "rekap_po"]
    assert "Rp 5.000.000" in agent.system


def test_bot_routes_owner_button_without_ai(tmp_path):
    from whatsapp_bot.app import Bot

    class Cfg(S):
        team = {"62812": "Budi"}
        timezone = "Asia/Jakarta"

    class NoAI:
        def reply(self, *a, **k):
            raise AssertionError("AI tidak boleh dipanggil untuk keputusan persetujuan")

    class WA(FakeWA):
        def mark_read(self, i):
            pass

    sh, wa = FakeSheets(_draf()), WA()
    bot = Bot(settings=Cfg(), sheets=sh, wa=wa, agent=NoAI(), store=Store(str(tmp_path / "b.db")))
    sh.draf["Notif terkirim"] = "ya"
    bot.handle({"id": "m1", "from": "62811", "type": "interactive", "text": "Setuju", "button_id": "ok:PBG-202612-3"})
    assert sh.draf["Status"] == "Disetujui" and wa.sent[-1][0] == "62811"
    # nomor asing diabaikan total
    bot.handle({"id": "m2", "from": "62899", "type": "text", "text": "setuju PBG-202612-3"})
    # anggota tim tidak bisa menyetujui: pesannya masuk ke AI, bukan ke jalur persetujuan
    class Echo:
        def reply(self, ctx, hist, text, image=None):
            return "dijawab AI"
    bot.agent = Echo()
    bot.handle({"id": "m3", "from": "62812", "type": "text", "text": "setuju PBG-202612-3"})
    assert wa.sent[-1] == ("62812", "dijawab AI")


def test_google_credentials_optional():
    from whatsapp_bot.config import _load_credentials
    assert _load_credentials("") is None
    assert _load_credentials('{"a": 1}') == {"a": 1}


def test_google_client_uses_default_credentials(monkeypatch):
    import types
    import google.auth
    from whatsapp_bot.sheets import _google_client, GOOGLE_SCOPES
    seen = {}
    monkeypatch.setattr(google.auth, "default", lambda scopes: (seen.setdefault("scopes", scopes), "proj"))
    fake = types.SimpleNamespace(authorize=lambda c: ("client", c),
                                 service_account_from_dict=lambda d, scopes: ("sa", d))
    assert _google_client(fake, None)[0] == "client"
    assert seen["scopes"] == GOOGLE_SCOPES
    assert _google_client(fake, {"x": 1}) == ("sa", {"x": 1})


class _FakeWS:
    def __init__(self, title, rows, formulas=None, id=0):
        self.title, self.rows, self.id = title, [list(r) for r in rows], id
        self.formulas = formulas if formulas is not None else [list(r) for r in rows]
        self.cells = {}

    def get_all_values(self):
        return self.rows

    def get(self, value_render_option=None):
        return self.formulas

    def row_values(self, n):
        return self.rows[n - 1]

    def insert_row(self, values, index):
        self.rows.insert(index - 1, [""] * len(self.rows[0]))
        self.formulas.insert(index - 1, [""] * len(self.rows[0]))

    def batch_update(self, data, value_input_option=None):
        for d in data:
            self.cells[d["range"]] = d["values"][0][0]

    def update_acell(self, label, value):
        self.cells[label] = value


def test_tulis_po_creates_tab_from_template():
    from datetime import datetime
    from whatsapp_bot.config import Project
    from whatsapp_bot.sheets import Sheets
    rekap = _FakeWS("Rekap Payment 2026", [["No", "Tanggal", "Nama Vendor", "Total P.O", "Status", "Keterangan"],
                                           ["TOTAL", "", "", "0", "", ""]],
                    [["No", "Tanggal", "Nama Vendor", "Total P.O", "Status", "Keterangan"],
                     ["TOTAL", "", "", "=SUM(D2:D2)", "", ""]])
    tmpl_rows = [["NO.", "URAIAN", "SATUAN", "VOLUME", "KETERANGAN", "HARGA", "TOTAL", "Tanggal"]] + \
        [[str(i), "", "", "", "", "", "0", ""] for i in range(1, 4)] + [["TOTAL", "", "", "", "", "", "0", ""]]
    tmpl_f = [tmpl_rows[0]] + [[str(i), "", "", "", "", "", f"=D{i+1}*F{i+1}", ""] for i in range(1, 4)] + \
        [["TOTAL", "", "", "", "", "", "=SUM(G2:G4)", ""]]
    template = _FakeWS("TEMPLATE", tmpl_rows, tmpl_f, id=7)
    created = {}

    class _Sh:
        def worksheets(self):
            return [rekap, template]

        def duplicate_sheet(self, sid, insert_sheet_index=None, new_sheet_name=None):
            assert sid == 7
            ws = _FakeWS(new_sheet_name, tmpl_rows, tmpl_f)
            created["ws"] = ws
            return ws

    class _Gc:
        def list_spreadsheet_files(self, folder_id):
            return [{"id": "f1", "name": "PO DESEMBER POLMAN 2026"}]

        def open_by_key(self, key):
            return _Sh()

    s = Sheets.__new__(Sheets)
    s.gc = _Gc()
    proj = Project("POLMAN", "YTP 917 Polewali Mandar", "folder", "POLMAN")
    res = s.tulis_po(proj, datetime(2026, 12, 3, 9), "TB Fajar",
                     [{"uraian": "Semen 50 kg", "satuan": "Zak", "volume": 10, "harga": 51500},
                      {"uraian": "Pasir", "satuan": "M3", "volume": 2, "harga": 250000}], "")
    ws = created["ws"]
    assert ws.title == "1" and res["detail"] == "tab 1"
    assert ws.cells["B2"] == "Semen 50 kg" and ws.cells["E2"] == "TB Fajar" and ws.cells["E3"] == "TB Fajar"
    assert "G2" not in ws.cells  # rumus total baris tidak ditimpa
    assert rekap.cells["D2"] == "='1'!G5"  # Total P.O menunjuk TOTAL tab per-PO
    assert rekap.cells["E2"] == PENDING
