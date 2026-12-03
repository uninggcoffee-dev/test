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
        return [self.draf] if status is None or self.draf["Status"] == status else []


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
    assert names == ["cari_barang", "cari_supplier", "catat_permintaan", "ajukan_po", "status_po", "rekap_po",
                     "laporan_bulanan"]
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


# ---------------------------------------------------------------- tanya harga & tawar ke supplier

import time as _time

from whatsapp_bot.supplier import SAFE_REPLY, SupplierAgent, SupplierCtx, SupplierDesk, is_commitment
from whatsapp_bot.wa import template_param


class SupCfg:
    owner_number = "62811"
    team = {"62812": "Budi"}
    allowed_numbers = {"62811", "62812"}
    suppliers = {"62877": "UD Berkah", "62878": "TB Maju"}
    rfq_template = "tanya_harga"
    template_lang = "id"
    approval_template = ""
    max_putaran_tawar = 2
    timezone = "Asia/Jakarta"
    claude_model = "claude-opus-5-5"

    def supplier_number(self, nama):
        return next((k for k, v in self.suppliers.items() if v.lower() == nama.strip().lower()), "")


class PenawaranSheets(FakeSheets):
    def __init__(self, draf=None):
        super().__init__(draf or _draf())
        self.pen = []

    def tambah_penawaran(self, d):
        self.pen.append(dict(d))

    def daftar_penawaran(self, **f):
        return [d for d in self.pen if all(str(d.get(k, "")) == str(v) for k, v in f.items())]

    def ubah_penawaran(self, pid, **f):
        next(d for d in self.pen if d["ID"] == pid).update(f)


class SupWA(FakeWA):
    def __init__(self):
        super().__init__()
        self.sup = []

    def send_supplier_text(self, to, body):
        assert to in SupCfg.suppliers
        self.sup.append(("text", to, body))

    def send_supplier_template(self, to, name, lang, params):
        assert to in SupCfg.suppliers
        self.sup.append(("template", to, params))

    def mark_read(self, i):
        pass


def test_supplier_guard_separate_from_team():
    wa = WhatsApp("t", "pn", {"62811"}, http=object(), suppliers={"62877"})
    with pytest.raises(NotAllowedRecipient):
        wa.send_text("62877", "x")  # supplier tidak bisa dikirimi lewat jalur biasa
    with pytest.raises(NotAllowedRecipient):
        wa.send_supplier_text("62899", "x")  # nomor tak terdaftar
    with pytest.raises(NotAllowedRecipient):
        wa.send_supplier_text("62811", "x")  # nomor internal bukan supplier
    assert template_param("a\nb\t c     d") == "a; b; c d"


def test_commitment_filter():
    assert is_commitment("Oke deal Pak, kami ambil")
    assert is_commitment("Silakan dikirim besok")
    assert is_commitment("Nanti kami transfer DP")
    assert not is_commitment("Apakah ada harga terbaik untuk 20 sak?")


def test_tanya_harga_template_when_window_closed_and_skips_unregistered(tmp_path):
    sh, wa, st = PenawaranSheets(), SupWA(), Store(str(tmp_path / "s.db"))
    desk = SupplierDesk(SupCfg(), sh, wa, st, lambda to, t: None)
    st.add("62878", "user", "halo")  # TB Maju baru saja chat -> jendela terbuka
    out = desk.tanya_harga(datetime(2026, 12, 1, 9), "Polman", "REQ-1", ["UD Berkah", "TB Maju", "Toko Asing"],
                           "Semen 50 kg 20 sak", "Site Polman", "2026-12-05", "Budi", "62812", None)
    kinds = {(k, to) for k, to, _ in wa.sup}
    assert kinds == {("template", "62877"), ("text", "62878")}
    assert "Toko Asing: nomor WA belum didaftarkan" in out
    assert [d["Status"] for d in sh.pen] == ["Ditanya", "Ditanya"] and sh.pen[0]["ID"] != sh.pen[1]["ID"]


def test_tawar_needs_owner_limit_and_respects_rounds(tmp_path):
    sh, wa, st = PenawaranSheets(), SupWA(), Store(str(tmp_path / "s.db"))
    notes = []
    desk = SupplierDesk(SupCfg(), sh, wa, st, lambda to, t: notes.append((to, t)))
    sh.pen.append({"ID": "TH-1", "Nomor supplier": "62877", "Supplier": "UD Berkah", "Proyek": "Polman",
                   "Status": "Ditanya", "Harga maks": "", "Putaran tawar": 0, "Nomor peminta": "62812"})
    ctx = SupplierCtx("62877", "UD Berkah", datetime(2026, 12, 1, 10))
    assert "belum memberi batas" in desk.tawar(ctx, "TH-1", 1_000_000)
    desk.atur_batas("TH-1", 1_200_000)
    assert "di atas batas" in desk.tawar(ctx, "TH-1", 1_300_000)
    assert "Boleh menawar" in desk.tawar(ctx, "TH-1", 1_100_000)
    assert "Boleh menawar" in desk.tawar(ctx, "TH-1", 1_150_000)
    assert "putaran tawar sudah habis" in desk.tawar(ctx, "TH-1", 1_150_000)
    # supplier lain tidak bisa menyentuh permintaan ini
    other = SupplierCtx("62878", "TB Maju", ctx.now)
    assert "bukan permintaan harga yang terbuka" in desk.catat(other, "TH-1", [], 0, "", "", "", False)
    out = desk.catat(ctx, "TH-1", [{"uraian": "Semen", "volume": 20, "harga": 60000}], 50000, "besok", "COD", "",
                     True)
    assert "Rp 1.250.000" in out and sh.pen[0]["Status"] == "Final"
    assert {to for to, _ in notes} == {"62812", "62811"}


def test_approve_sends_order_to_supplier_only_inside_window(tmp_path):
    st = Store(str(tmp_path / "s.db"))
    sh, wa = PenawaranSheets(), SupWA()
    out = Approvals(SupCfg(), sh, wa, st).decide("PBG-202612-3", True, datetime(2026, 12, 1, 9))
    assert wa.sup == [] and "https://wa.me/62877?text=" in out  # supplier belum chat -> Arif kirim manual
    sh2 = PenawaranSheets()
    st.add("62877", "user", "harga semen 60rb")
    out = Approvals(SupCfg(), sh2, wa, st).decide("PBG-202612-3", True, datetime(2026, 12, 1, 9))
    assert wa.sup == [("text", "62877", "Pak, pesan paku 2 kg")] and "sudah dikirim bot" in out


def test_supplier_message_never_approves_and_goes_to_supplier_agent(tmp_path):
    from whatsapp_bot.app import Bot

    class NoAI:
        def reply(self, *a, **k):
            raise AssertionError("pesan supplier tidak boleh ke agent internal")

    class FakeSupplierAgent:
        def __init__(self):
            self.calls = []

        def reply(self, ctx, hist, text):
            self.calls.append((ctx.number, text))
            return "Terima kasih, Pak. Untuk ongkirnya berapa?"

    sh, wa, sa = PenawaranSheets(), SupWA(), FakeSupplierAgent()
    bot = Bot(settings=SupCfg(), sheets=sh, wa=wa, agent=NoAI(), store=Store(str(tmp_path / "b.db")),
              supplier_agent=sa)
    bot.handle({"id": "m1", "from": "62877", "type": "interactive", "text": "Setuju", "button_id": "ok:PBG-202612-3"})
    assert sh.draf["Status"] == PENDING and sh.status_calls == []
    assert sa.calls == [("62877", "Setuju")] and wa.sup[-1][1] == "62877"


def test_supplier_agent_replaces_commitment_reply():
    class Block:
        def __init__(self, text):
            self.type, self.text = "text", text

    class Final:
        stop_reason = "end_turn"
        content = [Block("Baik Pak, deal ya, silakan dikirim besok.")]

    class Runner:
        def until_done(self):
            return Final()

    class Client:
        class beta:
            class messages:
                @staticmethod
                def tool_runner(**k):
                    return Runner()

    notes = []

    class Desk:
        notify_internal = staticmethod(lambda to, t: notes.append(to))

        def open_for(self, num):
            return [{"ID": "TH-1", "Proyek": "Polman", "Barang": "Semen", "Lokasi kirim": "Site",
                     "Tanggal butuh": "2026-12-05", "Status": "Ditanya", "Putaran tawar": 0}]

    agent = SupplierAgent(SupCfg(), Desk(), client=Client())
    out = agent.reply(SupplierCtx("62877", "UD Berkah", datetime(2026, 12, 1)), [], "harga 60rb, mau ambil?")
    assert out == SAFE_REPLY and notes == ["62811"]


def test_owner_only_limit_tool():
    from whatsapp_bot.agent import Context, PurchasingAgent

    class Cfg(SupCfg):
        projects = [PBG]
        batas_penawaran = 5_000_000

        def project(self, q):
            return PBG

    calls = []

    class Desk:
        def tanya_harga(self, *a):
            calls.append(a[-1])
            return "ok"

    agent = PurchasingAgent(Cfg(), sheets=None, notify_owner=lambda d: "", client=object(), desk=Desk())
    team_tools = {t.to_dict()["name"]: t for t in agent.tools(Context("62812", "Budi", False, datetime(2026, 12, 1)))}
    owner_tools = {t.to_dict()["name"] for t in agent.tools(Context("62811", "Arif", True, datetime(2026, 12, 1)))}
    assert "tanya_harga" in team_tools and "atur_batas_tawar" not in team_tools and "atur_batas_tawar" in owner_tools
    team_tools["tanya_harga"].call({"proyek": "PBG", "suppliers": ["UD Berkah"], "barang": "Semen",
                                    "lokasi_kirim": "Site", "tanggal_butuh": "2026-12-05",
                                    "batas_harga_total": 999})
    assert calls == [None]  # batas dari tim lapangan diabaikan


def test_supplier_numbers_from_master_sheet(tmp_path):
    from whatsapp_bot.app import Bot

    class Cfg(SupCfg):
        def __init__(self):
            self.suppliers = {"62877": "UD Berkah"}  # dari SUPPLIER_NUMBERS

    class SheetSup(PenawaranSheets):
        def nomor_supplier(self):
            return {"6281234567890": "TB Maju", "62811": "Nomor Arif"}

    class Silent:
        def reply(self, *a, **k):
            return ""

    cfg, wa = Cfg(), SupWA()
    wa.suppliers = set()
    bot = Bot(settings=cfg, sheets=SheetSup(), wa=wa, agent=Silent(), store=Store(str(tmp_path / "c.db")),
              supplier_agent=Silent())
    bot.refresh_suppliers()
    assert cfg.suppliers == {"6281234567890": "TB Maju", "62877": "UD Berkah"}  # nomor internal tidak jadi supplier
    assert wa.suppliers == {"6281234567890", "62877"}


# ---------------------------------------------------------------- nota -> keuangan -> bukti -> supplier

class PayCfg(SupCfg):
    def __init__(self):
        self.suppliers = {"62877": "UD Berkah"}
        self.finance = {"62899": "Ica"}
        self.receivers = {"62855": "Alvin"}
        self.team = {"62812": "Budi"}

    @property
    def allowed_numbers(self):
        return set(self.team) | set(self.finance) | set(self.receivers) | {self.owner_number}


class PayWA(SupWA):
    def __init__(self):
        super().__init__()
        self.media = []
        self.n = 0

    def download_media(self, mid):
        return b"img", "image/jpeg"

    def upload_media(self, data, mime, filename="file"):
        self.n += 1
        return f"up{self.n}"

    def send_media(self, to, kind, mid, caption="", filename=""):
        assert to in PayCfg().allowed_numbers
        self.media.append(("internal", to, mid, caption))

    def send_supplier_media(self, to, kind, mid, caption="", filename=""):
        assert to in SupCfg.suppliers
        self.media.append(("supplier", to, mid, caption))


def _approved():
    d = _draf()
    d.update({"Status": "Disetujui", "Nota": "", "Dibayar": ""})
    return d


def test_nota_flow_end_to_end(tmp_path):
    from whatsapp_bot.app import Bot

    class NoAI:
        def reply(self, *a, **k):
            raise AssertionError("alur nota/bukti tidak lewat AI")

    sh, wa = PenawaranSheets(_approved()), PayWA()
    bot = Bot(settings=PayCfg(), sheets=sh, wa=wa, agent=NoAI(), store=Store(str(tmp_path / "p.db")),
              supplier_agent=NoAI())
    img = {"id": "m-in", "kind": "image", "mime": "image/jpeg", "filename": ""}
    # 1. supplier kirim nota -> diteruskan ke Ica, ditautkan ke PO
    bot.handle({"id": "a", "from": "62877", "type": "image", "text": "nota paku", "media": img})
    assert wa.media[0][:2] == ("internal", "62899") and "PBG-202612-3" in wa.media[0][3]
    assert sh.draf["Nota"] and wa.sup[-1][0] == "text"  # supplier dapat konfirmasi
    # anggota tim biasa tidak bisa menandai lunas
    class Echo:
        def reply(self, ctx, hist, text, image=None):
            return "AI"
    bot.agent = Echo()
    bot.handle({"id": "b", "from": "62812", "type": "text", "text": "bayar PBG-202612-3"})
    assert sh.draf["Status"] == "Disetujui"
    bot.agent = NoAI()
    # 2. Ica kirim bukti -> tombol pilih PO
    bot.handle({"id": "c", "from": "62899", "type": "image", "text": "", "media": img})
    to, body, buttons = wa.sent[-1]
    assert to == "62899" and buttons == [("bayar:PBG-202612-3", "PBG-202612-3")]
    # 3. Ica tekan tombol -> bukti ke supplier, status "Sudah dibayar", Arif dikabari
    bot.handle({"id": "d", "from": "62899", "type": "interactive", "text": "PBG-202612-3",
                "button_id": "bayar:PBG-202612-3"})
    assert wa.media[-1][:2] == ("supplier", "62877")
    assert sh.status_calls[-1] == ("file", 3, "Sudah dibayar") and sh.draf["Status"] == "Disetujui"
    assert any(m[0] == "62811" and "Sudah dibayar" in m[1] for m in wa.sent if len(m) == 2)
    # Ica tidak bisa menandai barang diterima
    bot.handle({"id": "d2", "from": "62899", "type": "text", "text": "terima PBG-202612-3"})
    assert sh.draf.get("Diterima", "") == ""
    # 4. Alvin kirim foto barang -> tombol -> diterima -> Sudah Selesai
    bot.handle({"id": "d3", "from": "62855", "type": "image", "text": "", "media": img})
    assert wa.sent[-1][2] == [("terima:PBG-202612-3", "PBG-202612-3")]
    bot.handle({"id": "d4", "from": "62855", "type": "interactive", "text": "x", "button_id": "terima:PBG-202612-3"})
    assert [b[1] for b in wa.sent[-1][2]] == ["Sesuai", "Kurang", "Rusak"] and "Paku" in wa.sent[-1][1]
    bot.handle({"id": "d5", "from": "62855", "type": "interactive", "text": "Sesuai",
                "button_id": "trm_ok:PBG-202612-3"})
    assert sh.status_calls[-1] == ("file", 3, "Sudah Selesai") and sh.draf["Status"] == "Selesai"
    # tidak bisa dibayar dua kali
    bot.handle({"id": "e", "from": "62899", "type": "text", "text": "bayar PBG-202612-3"})
    assert "tidak menunggu pembayaran" in wa.sent[-1][1] or "Bukti transfer belum ada" in wa.sent[-1][1]


def test_bukti_not_sent_to_supplier_outside_window(tmp_path):
    from whatsapp_bot.payments import Payments
    sh, wa, st = PenawaranSheets(_approved()), PayWA(), Store(str(tmp_path / "q.db"))
    notes = []
    pay = Payments(PayCfg(), sh, wa, st, lambda to, t: notes.append(to))
    img = {"id": "m-in", "kind": "image", "mime": "image/jpeg", "filename": ""}
    out = pay.bukti_dari_finance("62899", {"text": "bukti PBG-202612-3", "media": img}, datetime(2026, 12, 2, 9))
    assert "BELUM terkirim" in out and not [m for m in wa.media if m[0] == "supplier"]
    assert sh.status_calls[-1][2] == "Sudah dibayar" and notes == ["62811"]


def test_receive_before_payment(tmp_path):
    from whatsapp_bot.payments import Payments
    sh, wa, st = PenawaranSheets(_approved()), PayWA(), Store(str(tmp_path / "r.db"))
    notes = []
    pay = Payments(PayCfg(), sh, wa, st, lambda to, t: notes.append((to, t)))
    now = datetime(2026, 12, 2, 9)
    assert "Hanya penerima barang" in pay.tandai_diterima("62812", "PBG-202612-3", now)
    out = pay.tandai_diterima("62855", "PBG-202612-3", now)
    assert "Menunggu pembayaran" in out and sh.status_calls[-1][2] == "Sedang Proses"
    assert {to for to, _ in notes} == {"62811", "62899"}  # Arif dan Ica dikabari
    img = {"id": "m-in", "kind": "image", "mime": "image/jpeg", "filename": ""}
    out = pay.bukti_dari_finance("62899", {"text": "PBG-202612-3", "media": img}, now)
    assert "Sudah Selesai" in out and sh.status_calls[-1][2] == "Sudah Selesai" and sh.draf["Status"] == "Selesai"


def test_receive_problem_blocks_completion(tmp_path):
    from whatsapp_bot.app import Bot

    class NoAI:
        def reply(self, *a, **k):
            raise AssertionError("tidak lewat AI")

    sh, wa = PenawaranSheets(_approved()), PayWA()
    bot = Bot(settings=PayCfg(), sheets=sh, wa=wa, agent=NoAI(), store=Store(str(tmp_path / "k.db")),
              supplier_agent=NoAI())
    bot.handle({"id": "1", "from": "62855", "type": "interactive", "text": "Rusak", "button_id": "trm_rusak:PBG-202612-3"})
    assert sh.draf["Diterima"].startswith("MASALAH rusak") and sh.draf["Status"] == "Disetujui"
    assert any(m[0] == "62899" and "tahan pembayaran" in m[1] for m in wa.sent if len(m) == 2)
    bot.handle({"id": "2", "from": "62855", "type": "text", "text": "2 kg paku berkarat"})
    assert wa.sent[-1] == ("62855", "Terima kasih, keterangan sudah diteruskan ke Arif.")
    assert any(m[0] == "62811" and "berkarat" in m[1] for m in wa.sent if len(m) == 2)
    # pembayaran tidak menyelesaikan PO selama masih bermasalah
    img = {"id": "m-in", "kind": "image", "mime": "image/jpeg", "filename": ""}
    bot.handle({"id": "3", "from": "62899", "type": "image", "text": "PBG-202612-3", "media": img})
    assert sh.status_calls[-1][2] == "Sudah dibayar" and sh.draf["Status"] == "Disetujui"
    # Arif menyelesaikan masalah
    bot.handle({"id": "4", "from": "62811", "type": "text", "text": "terima PBG-202612-3"})
    assert sh.status_calls[-1][2] == "Sudah Selesai" and sh.draf["Status"] == "Selesai"


def test_cek_nota_total_and_rekening():
    from whatsapp_bot.nota import cek_nota, fingerprint
    fp, last4 = fingerprint("123-456-7890")
    assert last4 == "7890" and len(fp) == 12
    ok = {"total": 160000, "rek_fp": fp, "rek_last4": last4, "rekening_bank": "BRI"}
    assert cek_nota("160000", ok, [{"rek_fp": fp, "rek_last4": last4}]) == []
    beda = cek_nota("160000", {**ok, "total": 175000}, [])
    assert "TOTAL BEDA" in beda[0] and "Rp 15.000" in beda[0]
    fp2, l2 = fingerprint("9999888877")
    rek = cek_nota("160000", {**ok, "rek_fp": fp2, "rek_last4": l2}, [{"rek_fp": fp, "rek_last4": last4}])
    assert "REKENING BERUBAH" in rek[0] and "8877" in rek[0]
    assert "tidak terbaca" in cek_nota("160000", None, [])[0]


def test_nota_warning_reaches_finance(tmp_path):
    from whatsapp_bot.payments import Payments

    class Reader:
        def read(self, data, mime):
            return {"total": 200000, "rek_fp": "", "rek_last4": "", "rekening_bank": None}

    sh, wa, st = PenawaranSheets(_approved()), PayWA(), Store(str(tmp_path / "n.db"))
    pay = Payments(PayCfg(), sh, wa, st, lambda to, t: None, reader=Reader())
    img = {"id": "m-in", "kind": "image", "mime": "image/jpeg", "filename": ""}
    pay.nota_dari_supplier("62877", "UD Berkah", {"text": "", "media": img}, datetime(2026, 12, 2, 9))
    assert "TOTAL BEDA" in wa.media[0][3] and '"total": 200000' in sh.draf["Nota"]


# ---------- Jadwal: pengingat & persetujuan otomatis ----------
from whatsapp_bot.jadwal import Jadwal


class JCfg:
    owner_number = "62811"
    auto_approve_max = 2_000_000
    auto_approve_hours = 4
    auto_approve_daily = 5_000_000
    remind_approval_hours = 2
    remind_nota_days = 3
    finance = {"62838": "Ica"}
    receivers = {"62896": "Alvin"}
    allowed_numbers = {"62811", "62838", "62896", "62812"}


class JSheets:
    def __init__(self, rows):
        self.rows = rows

    def daftar_draf(self, status=None):
        return [r for r in self.rows if status is None or r["Status"] == status]


class JApprovals:
    def __init__(self, sheets):
        self.sheets, self.calls = sheets, []

    def decide(self, draf_id, approve, now, oleh="Arif"):
        self.calls.append((draf_id, oleh))
        for r in self.sheets.rows:
            if r["ID"] == draf_id:
                r["Status"], r["Diputuskan"] = "Disetujui", f"{now:%d-%m-%y %H:%M} {oleh}"
        return "ok"


def _jadwal(tmp_path, rows):
    sheets = JSheets(rows)
    sent = []
    appr = JApprovals(sheets)
    j = Jadwal(JCfg(), sheets, appr, Store(str(tmp_path / "j.db")), lambda to, t: sent.append((to, t)))
    return j, appr, sent


def _po(i, total, dibuat="2026-12-01 08:00", status=PENDING, **kw):
    return {"ID": i, "Vendor": "Toko A", "Total": str(total), "Status": status, "Dibuat": dibuat,
            "Nomor peminta": "62812", **kw}


def test_jadwal_auto_approve_kecil_dengan_batas_harian(tmp_path):
    rows = [_po("D1", 2_000_000), _po("D2", 2_000_000), _po("D3", 2_000_000), _po("D4", 2_500_000)]
    j, appr, sent = _jadwal(tmp_path, rows)
    done = j.tick(datetime(2026, 12, 1, 12, 15))
    assert [c[0] for c in appr.calls] == ["D1", "D2"]  # D3 melewati batas Rp 5 juta/hari
    assert "otomatis" in appr.calls[0][1]
    assert "ingat_setuju:D3" in done and "ingat_setuju:D4" in done  # D4 di atas Rp 2 juta: hanya diingatkan
    assert all(to == "62811" for to, _ in sent)
    # putaran berikut di hari yang sama: tidak ada auto lagi, pengingat tidak diulang
    assert j.tick(datetime(2026, 12, 1, 12, 30)) == []
    # batas harian dihitung dari sheet: server baru (memori kosong) tetap tidak meloloskan D3
    (tmp_path / "baru").mkdir()
    j2, appr2, _ = _jadwal(tmp_path / "baru", rows)
    j2.tick(datetime(2026, 12, 1, 13, 0))
    assert appr2.calls == []


def test_jadwal_belum_4_jam_hanya_diingatkan(tmp_path):
    j, appr, sent = _jadwal(tmp_path, [_po("D1", 500_000)])
    assert j.tick(datetime(2026, 12, 1, 9, 0)) == []  # baru 1 jam
    assert j.tick(datetime(2026, 12, 1, 10, 30)) == ["ingat_setuju:D1"]
    assert appr.calls == []


def test_jadwal_diam_di_luar_jam_kerja(tmp_path):
    j, appr, sent = _jadwal(tmp_path, [_po("D1", 500_000, dibuat="2026-11-30 08:00")])
    assert j.tick(datetime(2026, 12, 1, 21, 0)) == []
    assert j.tick(datetime(2026, 12, 1, 5, 0)) == []
    assert appr.calls == [] and sent == []


def test_jadwal_barang_telat_dan_nota_belum_dibayar(tmp_path):
    import json as _json
    rows = [
        _po("D1", 3_000_000, status="Disetujui", **{"Janji kirim": "2026-11-28"}),
        _po("D2", 3_000_000, status="Disetujui", **{"Janji kirim": "2026-11-28", "Diterima": "01-12-26 sesuai"}),
        _po("D3", 3_000_000, status="Disetujui", Nota=_json.dumps({"waktu": "2026-11-27 10:00"})),
        _po("D4", 3_000_000, status="Disetujui", Nota=_json.dumps({"waktu": "2026-11-30 10:00"})),
    ]
    j, appr, sent = _jadwal(tmp_path, rows)
    done = j.tick(datetime(2026, 12, 1, 9, 0))
    assert sorted(done) == ["nota:D3", "telat:D1"]
    telat = {to for to, t in sent if "D1" in t}
    assert telat == {"62811", "62812", "62896"}
    assert [to for to, t in sent if "Nota PO D3" in t] == ["62838"]
    assert j.tick(datetime(2026, 12, 1, 15, 0)) == []  # sekali sehari
    assert sorted(j.tick(datetime(2026, 12, 2, 9, 0))) == ["nota:D3", "telat:D1"]


def test_jadwal_batas_kirim_jam_17_dan_lembur(tmp_path):
    rows = [
        _po("D1", 1_000, status="Disetujui", **{"Janji kirim": "2026-12-01"}),
        _po("D2", 1_000, status="Disetujui", **{"Janji kirim": "2026-12-01 21:00"}),  # lembur malam
    ]
    j, _, sent = _jadwal(tmp_path, rows)
    assert j.tick(datetime(2026, 12, 1, 16, 45)) == []
    assert j.tick(datetime(2026, 12, 1, 17, 0)) == ["telat:D1"]
    assert "jam 17.00" in sent[0][1]
    assert j.tick(datetime(2026, 12, 1, 19, 45)) == []  # D2 belum lewat jam 21.00
    assert sorted(j.tick(datetime(2026, 12, 2, 7, 0))) == ["rekap_pagi", "telat:D1", "telat:D2"]


def test_keterangan_kirim_untuk_supplier():
    from whatsapp_bot.kirim import batas_kirim, keterangan_kirim
    assert keterangan_kirim("2026-12-05") == "2026-12-05, sampai lokasi sebelum jam 17.00"
    assert "lembur" in keterangan_kirim("2026-12-05 20:00")
    assert batas_kirim("2026-12-05") == datetime(2026, 12, 5, 17, 0)
    assert batas_kirim("2026-12-05 20.30") == datetime(2026, 12, 5, 20, 30)
    assert batas_kirim("besok") is None


def test_rekap_pagi_sekali_sehari(tmp_path):
    import json as _json
    rows = [
        _po("D1", 1_500_000, dibuat="2026-12-02 06:30"),
        _po("D2", 3_000_000, status="Disetujui", Proyek="POLMAN", Diputuskan="01-12-26 10:00 Arif",
            **{"Janji kirim": "2026-12-02"}),
        _po("D3", 2_000_000, status="Disetujui", Proyek="POLMAN", Diputuskan="25-11-26 10:00 Arif",
            Nota=_json.dumps({"waktu": "2026-12-01 10:00"})),
    ]
    j, _, sent = _jadwal(tmp_path, rows)
    assert j.tick(datetime(2026, 12, 2, 7, 0)) == ["rekap_pagi"]
    teks = sent[0][1]
    assert sent[0][0] == "62811"
    assert "Menunggu persetujuan Bapak: 1 PO" in teks and "D1" in teks
    assert "datang hari ini" in teks and "D2" in teks
    assert "Nota belum dibayar: 1" in teks
    assert "POLMAN: Rp 3.000.000" in teks  # D3 disetujui minggu lalu, tidak dihitung
    assert "rekap_pagi" not in j.tick(datetime(2026, 12, 2, 8, 0))


def test_rekap_pagi_tidak_dikirim_siang(tmp_path):
    j, _, sent = _jadwal(tmp_path, [])
    assert j.tick(datetime(2026, 12, 2, 14, 0)) == []
    assert j.tick(datetime(2026, 12, 3, 7, 15)) == ["rekap_pagi"]
    assert "Tidak ada PO" in sent[0][1]


def test_cek_harga_naik_dan_cocok():
    from whatsapp_bot.harga import cek_harga
    master = [
        {"Kode": "MAT-1", "Nama Barang": "Semen 50 kg", "Satuan": "sak", "Harga terakhir": "Rp 60,000",
         "Supplier terakhir": "Toko A", "Tanggal terakhir": "2026-11-01"},
        {"Kode": "MAT-2", "Nama Barang": "Besi ulir 10 mm", "Satuan": "btg", "Harga terakhir": "Rp 100,000"},
    ]
    items = [
        {"uraian": "Semen Tonasa 50 kg", "satuan": "sak", "volume": 10, "harga": 70_000},   # naik 17%
        {"uraian": "Besi ulir 10 mm SNI", "satuan": "btg", "volume": 5, "harga": 105_000},  # naik 5%: aman
        {"uraian": "Pasir", "satuan": "m3", "volume": 1, "harga": 300_000},                  # tidak ada di master
        {"uraian": "Ongkos kirim", "satuan": "", "volume": 1, "harga": 50_000},
    ]
    naik, cocok = cek_harga(items, master)
    assert len(naik) == 1 and "HARGA NAIK 17%" in naik[0] and "Toko A" in naik[0]
    assert [c["kode"] for c in cocok] == ["MAT-1", "MAT-2"]
    # satuan beda = tidak dicocokkan
    assert cek_harga([{"uraian": "Semen 50 kg", "satuan": "zak", "harga": 90_000}], master) == ([], [])


def test_approval_body_shows_price_warning():
    d = {"ID": "X1", "Proyek": "P", "Vendor": "V", "Total": "1000", "Rincian": "[]",
         "Peringatan harga": "⚠️ HARGA NAIK 20%: Semen"}
    assert "HARGA NAIK 20%" in approval_body(d)


def test_ringkas_rekam_supplier():
    from whatsapp_bot.sheets import ringkas_rekam
    rows = [{"Supplier": "Toko A", "Tepat waktu": "ya", "Kondisi": "sesuai"},
            {"Supplier": "Toko A", "Tepat waktu": "tidak", "Kondisi": "rusak"},
            {"Supplier": "Toko A", "Tepat waktu": "-", "Kondisi": "sesuai"}]
    assert ringkas_rekam(rows) == {"toko a": "3 kiriman; tepat waktu 1/2; kurang/rusak 1x"}


class DuaPO(PenawaranSheets):
    """Dua PO disetujui untuk supplier yang sama, plus catatan rekam jejak."""
    def __init__(self):
        a, b = _approved(), _approved()
        b.update({"ID": "PBG-202612-4", "No PO": "4"})
        self.rows = {a["ID"]: a, b["ID"]: b}
        super().__init__(a)
        self.rekam = []

    def ambil_draf(self, i):
        return self.rows.get(i)

    def ubah_draf(self, i, **f):
        self.rows[i].update(f)

    def daftar_draf(self, status):
        return [d for d in self.rows.values() if status is None or d["Status"] == status]

    def catat_rekam(self, d):
        self.rekam.append(d)


def test_nota_dobel_tidak_dikaitkan_ke_po_lain(tmp_path):
    from whatsapp_bot.payments import Payments
    sh, wa = DuaPO(), PayWA()
    notes = []
    pay = Payments(PayCfg(), sh, wa, Store(str(tmp_path / "n.db")), lambda to, t: notes.append((to, t)))
    img = {"id": "m-in", "kind": "image", "mime": "image/jpeg", "filename": ""}
    now = datetime(2026, 12, 2, 9)
    pay.nota_dari_supplier("62877", "UD Berkah", {"media": img, "text": ""}, now)
    berisi = [i for i, d in sh.rows.items() if d.get("Nota")]
    assert len(berisi) == 1
    out = pay.nota_dari_supplier("62877", "UD Berkah", {"media": img, "text": ""}, now)  # file sama persis
    assert "sudah pernah" in out
    assert [i for i, d in sh.rows.items() if d.get("Nota")] == berisi  # PO kedua tidak ikut terisi
    assert "NOTA DOBEL" in wa.media[-1][3] and wa.media[-1][1] == "62899"
    assert any(to == "62811" and "NOTA DOBEL" in t for to, t in notes)


def test_bukti_transfer_dobel_ditolak(tmp_path):
    from whatsapp_bot.payments import Payments
    sh, wa = DuaPO(), PayWA()
    notes = []
    pay = Payments(PayCfg(), sh, wa, Store(str(tmp_path / "b.db")), lambda to, t: notes.append((to, t)))
    img = {"id": "m-in", "kind": "image", "mime": "image/jpeg", "filename": ""}
    now = datetime(2026, 12, 2, 9)
    pay.bukti_dari_finance("62899", {"text": "PBG-202612-3", "media": img}, now)
    assert sh.rows["PBG-202612-3"]["Dibayar"] and sh.rows["PBG-202612-3"]["Bukti"]
    out = pay.bukti_dari_finance("62899", {"text": "PBG-202612-4", "media": img}, now)
    assert "BUKTI DOBEL" in out and not sh.rows["PBG-202612-4"]["Dibayar"]
    assert any(to == "62811" and "BUKTI DOBEL" in t for to, t in notes)
    # PO yang sudah dibayar tidak bisa ditandai lagi
    pay.store.put("bukti:62899", '{"id": "x", "kind": "image"}')
    assert "sudah tercatat dibayar" in pay.tandai_lunas("62899", "PBG-202612-3", now)


def test_rekam_jejak_dicatat_saat_barang_diterima(tmp_path):
    from whatsapp_bot.payments import Payments
    sh = DuaPO()
    sh.rows["PBG-202612-3"]["Janji kirim"] = "2026-12-02"
    sh.rows["PBG-202612-4"]["Janji kirim"] = "2026-12-01"
    pay = Payments(PayCfg(), sh, PayWA(), Store(str(tmp_path / "rk.db")), lambda to, t: None)
    pay.tandai_diterima("62855", "PBG-202612-3", datetime(2026, 12, 2, 15, 0))
    pay.tandai_diterima("62855", "PBG-202612-4", datetime(2026, 12, 2, 9, 0), kondisi="rusak")
    pay.tandai_diterima("62811", "PBG-202612-4", datetime(2026, 12, 2, 11, 0))  # Arif menyelesaikan: tidak dihitung ulang
    assert [(r["PO"], r["Tepat waktu"], r["Kondisi"]) for r in sh.rekam] == [
        ("PBG-202612-3", "ya", "sesuai"), ("PBG-202612-4", "tidak", "rusak")]


def test_perbarui_harga_barang_di_master():
    from whatsapp_bot.sheets import Sheets
    ws = _FakeWS("Barang", [
        ["Kode", "Nama Barang", "Kategori", "Satuan", "Harga terakhir", "Harga terendah", "Harga tertinggi",
         "Supplier terakhir", "Supplier lain", "Jumlah pembelian", "Proyek", "Tanggal terakhir"],
        ["MAT-1", "Semen 50 kg", "material", "sak", "Rp 60,000", "Rp 55,000", "Rp 62,000", "Toko A", "", "3",
         "Proyek X", "2026-11-01"],
    ])

    class Master:
        def worksheet(self, t):
            assert t == "Barang"
            return ws

    sh = Sheets.__new__(Sheets)
    sh._master, sh._cache = Master(), {}
    n = sh.perbarui_harga_barang([{"kode": "MAT-1", "harga": 70_000}, {"kode": "MAT-9", "harga": 1}],
                                 "Toko B", "Proyek Y", "2026-12-02")
    assert n == 1
    assert ws.cells == {"E2": 70_000.0, "F2": 55_000.0, "G2": 70_000.0, "H2": "Toko B", "I2": "Toko A",
                        "J2": 4, "K2": "Proyek X; Proyek Y", "L2": "2026-12-02"}


def test_approve_updates_master_prices():
    calls = []

    class MasterSheets(FakeSheets):
        def perbarui_harga_barang(self, cocok, vendor, proyek, tanggal):
            calls.append((cocok, vendor, tanggal))
            return 1

    d = _draf()
    d["Harga master"] = '[{"kode": "MAT-1", "harga": 80000}]'
    Approvals(S, MasterSheets(d), FakeWA()).decide("PBG-202612-3", True, datetime(2026, 12, 1, 9))
    assert calls == [([{"kode": "MAT-1", "harga": 80000}], "UD Berkah", "2026-12-01")]


# ---------------------------------------------------------------- laporan bulanan
REKAP_CONTOH = [
    ["No", "Tanggal", "Nama Vendor", "Total P.O", "Sudah Selesai", "Keterangan"],
    ["1", "18/11/26", "Toko Online", " Rp 60.000 ", "Sudah Selesai"],
    ["2", "21/11/26", "TB Maju (Budi)", " Rp 2.000.000 ", "Sudah Selesai"],
    ["3", "23/11/26", "tb maju", " Rp 1.000.000 ", "Sudah dibayar"],
    ["4", "24/11/26", "UD Jaya", " Rp 500.000 ", "Sedang Proses"],
    ["5", "25/11/26", "UD Jaya", " Rp 900.000 ", "Dibatalkan"],
    ["6", "", "", "", ""],
    ["TOTAL", "", "", " Rp 4.460.000 "],
]
BULANAN_CONTOH = [
    ["NO.", "URAIAN ", "SATUAN", "VOLUME", "KETERANGAN", "HARGA", "TOTAL", "Tanggal"],
    ["1", "Sepatu Bot", "psg", "1", "Toko Online", " Rp 60.000 ", " Rp 60.000 ", "18-11-26"],
    ["2", "Balok 5x5", "batang", "50", "TB Maju", " Rp 40.000 ", " Rp 2.000.000 ", "21-11-26"],
    ["", "Balok 5x7", "batang", "36", "TB Maju"],
]
PER_PO_3 = [
    ["NO.", "URAIAN ", "SATUAN", "VOLUME", "KETERANGAN", "HARGA", "TOTAL"],
    ["1", "Balok  5x5", "batang", "20", "", " Rp 45.000 ", " Rp 900.000 "],
    ["2", "Paku 5cm", "kg", "4", "", " Rp 25.000 ", " Rp 100.000 "],
]


def test_parse_file_po_gabung_rekap_dan_detail():
    from whatsapp_bot.laporan import parse_file_po
    pos = parse_file_po(REKAP_CONTOH, {"November 2026": BULANAN_CONTOH, "3": PER_PO_3})
    assert [p.no for p in pos] == [1, 2, 3, 4, 5]
    assert pos[1].vendor == "TB Maju (Budi)" and pos[1].total == 2_000_000
    assert [i["uraian"] for i in pos[1].items] == ["Balok 5x5", "Balok 5x7"]
    assert pos[1].items[1]["harga"] is None and pos[1].items[1]["volume"] == 36
    assert [i["uraian"] for i in pos[2].items] == ["Balok  5x5", "Paku 5cm"]  # dari tab per-PO
    assert pos[3].items == []


def test_susun_laporan_per_proyek_supplier_barang():
    from whatsapp_bot.laporan import alias_supplier, baris_laporan, parse_file_po, ringkasan, susun
    pos = parse_file_po(REKAP_CONTOH, {"November 2026": BULANAN_CONTOH, "3": PER_PO_3})
    alias = alias_supplier([{"Nama Supplier": "TB Maju", "Nama lain di file PO": "tb maju; TB Maju Jaya"}])
    h = susun({"POLMAN": pos}, alias)
    assert h["proyek"] == [{"Proyek": "POLMAN", "Jumlah PO": 4, "Total": 3_560_000,
                            "Sudah dibayar/selesai": 3_060_000, "Belum dibayar": 500_000}]  # PO batal tidak dihitung
    assert [(x["Supplier"], x["Jumlah PO"], x["Total"]) for x in h["supplier"]] == [
        ("TB Maju", 2, 3_000_000), ("UD Jaya", 1, 500_000), ("Toko Online", 1, 60_000)]
    balok = next(b for b in h["barang"] if b["Barang"] == "Balok 5x5")
    assert (balok["Volume"], balok["Total"], balok["Harga terendah"], balok["Harga tertinggi"], balok["Jumlah PO"]) == \
        (70, 2_900_000, 40_000, 45_000, 2)
    teks = ringkasan(h, "November 2026")
    assert "Rp 3.560.000" in teks and "TB Maju Rp 3.000.000" in teks
    rows = baris_laporan(h, "Laporan", ["catatan"])
    assert ["PER PROYEK"] in rows and ["PER SUPPLIER"] in rows


def test_jadwal_laporan_tanggal_1_dikirim_ke_arif(tmp_path):
    class FakeLap:
        def __init__(self):
            self.calls = []

        def buat(self, th, bl, now):
            self.calls.append((th, bl))
            return f"Laporan {th}-{bl}", "link"

    sheets, sent, lap = JSheets([]), [], FakeLap()
    j = Jadwal(JCfg(), sheets, JApprovals(sheets), Store(str(tmp_path / "l.db")), lambda to, t: sent.append((to, t)), lap)
    done = j.tick(datetime(2027, 1, 1, 7, 0))
    assert lap.calls == [(2026, 12), (2027, 1)] and "laporan:2026-12" in done
    assert ("62811", "Laporan 2026-12") in sent
    j.tick(datetime(2027, 1, 1, 7, 15))
    assert len(lap.calls) == 2  # sekali sehari
    j.tick(datetime(2027, 1, 2, 7, 0))
    assert lap.calls[-1] == (2027, 1) and len([t for _, t in sent if t.startswith("Laporan")]) == 1


def test_harga_borongan_tidak_dianggap_harga_satuan():
    from whatsapp_bot.laporan import parse_file_po
    rekap = [["No", "Tanggal", "Nama Vendor", "Total P.O", "Status"], ["1", "1/11/26", "TB A", " Rp 2.000.000 ", ""]]
    detail = [["NO.", "URAIAN", "SATUAN", "VOLUME", "KETERANGAN", "HARGA", "TOTAL"],
              ["1", "Balok 5x5", "batang", "50", "", " Rp 2.000.000 ", " Rp 2.000.000 "],
              ["", "Balok 5x7", "batang", "36"]]
    items = parse_file_po(rekap, {"November 2026": detail})[0].items
    assert items[0]["harga"] is None and items[0]["total"] == 2_000_000


def test_laporan_format_lama_tab_per_tanggal_tanpa_vendor():
    from whatsapp_bot.laporan import parse_file_po, susun
    rekap = [["No", "Tanggal", "Nama Vendor", "Total P.O", "Status"],
             ["1", "02-10-26", "", " Rp 3.500.000 ", "Sudah Selesai"],
             ["2", "03-10-26", "", " Rp 1.000.000 ", "Sudah Selesai"],
             ["3", "", "", " Rp - ", ""]]
    tab = [["NO.", "URAIAN ", "SATUAN", "VOLUME", "KETERANGAN", "HARGA", "TOTAL", "Tanggal"],
           ["1", "Sewa pompa", "Unit", "1", "Pak Budi", " Rp 1.200.000 ", " Rp 1.200.000 ", "02-10-26"],
           ["2", "", "", "", "", "", " Rp - ", "02-10-26"],
           ["3", "Kabel NYM", "Roll", "2", "Toko Sinar", " Rp 900.000 ", " Rp 1.800.000 ", "02-10-26"],
           ["4", "Isolasi", "Pcs", "50", "", " Rp 10.000 ", " Rp 500.000 ", "02-10-26"]]
    pos = parse_file_po(rekap, {"Catatan Revisi": [["x"]], "021026": tab})
    assert [(p.no, p.total) for p in pos] == [(1, 3_500_000), (2, 1_000_000)]
    assert [i["vendor"] for i in pos[0].items] == ["Pak Budi", "Toko Sinar", "Toko Sinar"]
    h = susun({"P": pos}, {"pak budi": "Budi"})
    sup = {s["Supplier"]: s["Total"] for s in h["supplier"]}
    assert sup == {"Toko Sinar": 2_300_000, "Budi": 1_200_000, "(vendor tidak tercatat)": 1_000_000}
    assert sum(sup.values()) == h["proyek"][0]["Total"]


def test_laporan_nomor_po_dobel_tidak_hilang():
    from whatsapp_bot.laporan import parse_file_po
    rekap = [["No", "Tanggal", "Nama Vendor", "Total P.O", "Status"],
             ["1", "1/11/26", "UD A", " Rp 5.700.000 ", "Sudah Selesai"],
             ["1", "18/11/26", "Toko B", " Rp 60.000 ", "Sudah Selesai"]]
    assert [p.vendor for p in parse_file_po(rekap, {})] == ["UD A", "Toko B"]


def test_rincian_lebih_besar_dari_rekap_ikut_rekap():
    from whatsapp_bot.laporan import PO, susun
    po = PO(no=1, tanggal="", vendor="", total=1_000, status="",
            items=[{"uraian": "A", "vendor": "X", "total": 1_500}, {"uraian": "B", "vendor": "Y", "total": 500}])
    sup = {s["Supplier"]: s["Total"] for s in susun({"P": [po]}, {})["supplier"]}
    assert sup == {"X": 750, "Y": 250}


def test_project_folder_lain_from_env():
    from whatsapp_bot.config import load_settings
    env = {"WA_TOKEN": "t", "WA_PHONE_NUMBER_ID": "1", "WA_APP_SECRET": "s", "WA_VERIFY_TOKEN": "v",
           "OWNER_NUMBER": "0811", "MASTER_SHEET_ID": "m",
           "PROJECTS_JSON": '[{"kode": "PA", "nama": "Proyek A", "folder_id": "f1", "nama_file": "PROYEKA", '
                            '"folder_lain": ["f2"]}, {"kode": "X", "nama": "X", "folder_id": "f3", "nama_file": "X"}]'}
    s = load_settings(env)
    assert s.projects[0].folder_lain == ("f2",) and s.projects[1].folder_lain == ()


def test_nama_baku_tanpa_nama_kontak_dalam_kurung():
    from whatsapp_bot.laporan import alias_supplier, nama_baku
    alias = alias_supplier([{"Nama Supplier": "CV Logam Jaya (Rina)", "Nama lain di file PO": ""},
                            {"Nama Supplier": "TB Maju", "Nama lain di file PO": "Tb Maju (Andi)"}])
    assert nama_baku("CV Logam Jaya", alias) == "CV Logam Jaya (Rina)"
    assert nama_baku("Tb Maju (Dedi)", alias) == "TB Maju"
    assert nama_baku("Bu Sari", alias) == "Bu Sari"


def test_cek_file_po_temuan():
    from whatsapp_bot.laporan import alias_supplier, cek_file_po, parse_file_po
    rekap = [["No", "Tanggal", "Nama Vendor", "Total P.O", "Status"],
             ["1", "1/11/26", "UD A", " Rp 500.000 ", ""],
             ["1", "18/11/26", "Toko B", " Rp 60.000 ", ""],
             ["2", "19/11/26", "Toko Baru", " Rp 100.000 ", ""],
             ["TOTAL", "", "", " Rp 500.000 "]]
    detail = [["NO.", "URAIAN", "SATUAN", "VOLUME", "KETERANGAN", "HARGA", "TOTAL", "Tanggal"],
              ["1", "Sepatu", "psg", "1", "Toko B", " Rp 60.000 ", " Rp 60.000 ", "18-11-26"],
              ["2", "Paku", "kg", "2", "Toko Baru", " Rp 60.000 ", " Rp 120.000 ", "19-11-26"]]
    pos = parse_file_po(rekap, {"November 2026": detail})
    alias = alias_supplier([{"Nama Supplier": "UD A"}, {"Nama Supplier": "Toko B"}])
    t = cek_file_po(rekap, pos, alias)
    assert any("No PO 1 dipakai 2 kali" in x for x in t)
    assert any("UD A" in x and "rincian barang tidak ditemukan" in x for x in t)  # Sepatu milik PO 1 tgl 18
    assert any("Toko Baru" in x and "belum ada di tab Supplier" in x for x in t)
    assert any("selisih Rp 20.000" in x for x in t)
    assert any("Baris TOTAL" in x and "Rp 660.000" in x for x in t)


def test_xlsx_values_jadi_teks_seperti_sheets():
    import io
    import openpyxl
    from whatsapp_bot.laporan import parse_file_po
    from whatsapp_bot.sheets import xlsx_values
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Rekap Payment 2026"
    ws.append(["No", "Tanggal", "Nama Vendor", "Total P.O", "Status"])
    ws.append([1, datetime(2026, 11, 1), None, 1500000, "Sudah Selesai"])
    ws.append([2, None, None, None, None])
    d = wb.create_sheet("011126")
    d.append(["NO.", "URAIAN", "SATUAN", "VOLUME", "KETERANGAN", "HARGA", "TOTAL", "Tanggal"])
    d.append([1, "Semen", "Zak", 20, "TB Maju", 50000, 1000000.0, datetime(2026, 11, 1)])
    d.append([2, None, None, None, None, None, 0, datetime(2026, 11, 1)])
    d.append([3, "Pasir", "m3", 2, "UD Jaya", 250000, 500000, datetime(2026, 11, 1)])
    buf = io.BytesIO()
    wb.save(buf)
    data = xlsx_values(buf.getvalue())
    assert data["Rekap Payment 2026"][1][:4] == ["1", "01-11-26", "", "1500000"]
    pos = parse_file_po(data.pop("Rekap Payment 2026"), data)
    assert [(p.no, p.total) for p in pos] == [(1, 1_500_000)]
    assert [(i["uraian"], i["vendor"], i["total"]) for i in pos[0].items] == [
        ("Semen", "TB Maju", 1_000_000), ("Pasir", "UD Jaya", 500_000)]


def test_keterangan_catatan_bukan_vendor():
    from whatsapp_bot.laporan import _catatan
    assert _catatan("isi 5 unit") and _catatan("before deliv barang") and _catatan("3 PCS")
    assert not _catatan("Toko Online (2 unit)") and not _catatan("TB Maju") and not _catatan("UD Jaya 20Ft")


def test_nama_baku_kata_sama_tanpa_sapaan():
    from whatsapp_bot.laporan import alias_supplier, nama_baku
    alias = alias_supplier([{"Nama Supplier": "Pak Budi"}, {"Nama Supplier": "Sinar Kusen Kaca"},
                            {"Nama Supplier": "Toko Maju Jaya"}, {"Nama Supplier": "UD Maju Makmur"}])
    assert nama_baku("Budi", alias) == "Pak Budi"
    assert nama_baku("Sinar Kaca", alias) == "Sinar Kusen Kaca"
    assert nama_baku("Maju", alias) == "Maju"  # cocok dengan dua supplier: tidak ditebak
