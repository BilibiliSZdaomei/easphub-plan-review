"""Tiny synthetic workbooks for the negotiated V2 upload and download paths."""
from gzip import compress
from hashlib import sha256
from io import BytesIO
import json
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.reader.strings import read_string_table

from backend import catalog_transfer as catalog, import_excel, import_transfer as upload
from backend import template_transfer as download, v4_sources as vs
from backend.exporting import cached_book
from test_template_transfer import pack
from test_api import clients, P
from test_v4_1217 import create_v4_draft


def parts(price=b"7", strings=b"<sst/>"):
    def sheet(value):
        return b"<s>" + b"".join(
            b'<row r="%d"><c r="A%d"><v>%s</v></c></row>' % (i, i, value)
            for i in range(1, 150)
        ) + b"</s>"
    return sheet(price), sheet(b"0"), strings


def packet(xml, changed=False):
    original = pack([("plan", b"private"), *zip(catalog.UPLOAD, xml)])
    header = b"PRU2" + sha256(original).digest() + b"\3"
    cursor, body = 0, b""
    with ZipFile(BytesIO(original)) as book:
        for i, name in enumerate(catalog.UPLOAD):
            entry = book.getinfo(name)
            start = entry.header_offset + len(entry.FileHeader())
            payload = b""
            if i == 0 and changed:
                shape = b'+\1><c r="A\1><v>\2</v></c></row>'
                payload = compress(b"<s>\0" + shape + b"\3" + b"42" +
                                   (b"\0" + b"0\3" + b"42") * 147 +
                                   b"\0" + shape + b"</s>\3" + b"42")
            header += upload.PART.pack(start, entry.compress_size, len(payload), sha256(xml[i]).digest())
            body += original[cursor:start] + payload
            cursor = start + entry.compress_size
    return original, header + body + original[cursor:]


@pytest.mark.parametrize("changed", [False, True])
def test_reuse_only_identical_xml_and_verify_changed_rows(monkeypatch, changed):
    installed = pack(zip(catalog.NAMES, parts()))
    monkeypatch.setattr(catalog, "DIGESTS", tuple(sha256(row).hexdigest() for row in parts()))
    original, payload = packet(parts(b"42") if changed else parts(), changed)
    assert upload.needs_reference(payload)
    restored, digest = upload.restore_upload(payload, installed)
    assert digest == sha256(original).hexdigest()
    with ZipFile(BytesIO(restored)) as a, ZipFile(BytesIO(original)) as b:
        assert a.testzip() is None and a.namelist() == b.namelist()
        assert all(a.read(n) == b.read(n) for n in a.namelist())
    for bad in (None, b"invalid", pack(zip(catalog.NAMES, parts(strings=b"other")))):
        with pytest.raises(ValueError):
            upload.restore_upload(payload, bad)
    for pos in (36, 37, 49, 37 + 2 * upload.PART.size + 12):
        altered = bytearray(payload)
        altered[pos] ^= 0x10
        with pytest.raises(ValueError):
            upload.restore_upload(bytes(altered), installed)


def test_reference_mismatch_rejected_before_enqueue(clients):
    planner = clients[0]
    _, _, path = create_v4_draft(planner)
    version = planner.get(P + path).json()["id"]
    response = planner.post(P + "/imports", files={"file": ("sample.xlsx", packet(parts())[1], upload.REUSE_MEDIA)},
                            data={"kind": "plan", "version_id": version, "warehouse": "UK_MAIN"})
    assert response.status_code == 415


def test_download_uses_actual_sheets_and_sanitized_strings(monkeypatch):
    def workbook(xml):
        return pack([("plan", b"current rows"), *zip(download.EXPORT_TAIL, (xml[2], *xml[:2]))])
    original = parts()
    archive = pack(zip(catalog.NAMES, original))
    monkeypatch.setattr(catalog, "installed", lambda db: archive)
    key = "".join(sha256(part).hexdigest() for part in original)

    def transfer(xml):
        data = download.verified_transfer(None, workbook(xml), key)
        if data:
            size = int.from_bytes(data[:4], "little")
            return json.loads(data[4:4 + size])
    assert transfer(original)["sizes"] == []
    assert transfer(parts(b"10")) is None
    changed = transfer(parts(strings=b"sanitized"))
    assert changed["key"] != key and len(changed["sizes"]) == 1
    assert transfer((original[0], b"changed", original[2])) is None


def test_cache_key_covers_only_checked_members_and_rejects_edits():
    paths = ("price.xml", "volume.xml", "strings.xml", "xl/styles.xml", "plan.xml")

    class Book:
        data_only = True
        _plan_strings = paths[2]
        epoch = None

        def __getitem__(self, path):
            return SimpleNamespace(_worksheet_path=path)

    def key(changed=None):
        data = pack([(p, b"edit" if p == changed else b"same") for p in paths])
        book = Book()
        with ZipFile(BytesIO(data)) as book._archive:
            return import_excel.catalog_key(book, paths[:2])

    assert key() and key() == key(paths[-1])
    assert all(key() != key(p) for p in paths[:-1])


def test_rechecked_index_applies_current_defaults_and_revalidates_edits(monkeypatch):
    calls, identity = [], [1]
    monkeypatch.setattr(vs, "_checked_catalog", None)
    monkeypatch.setattr(import_excel, "catalog_key", lambda *_: identity[0])

    def read(*args, provided, euros):
        provided["item"] = {0}
        calls.append(True)
        return {"item": [str(identity[0]), None]}
    monkeypatch.setattr(vs, "read_columns", read)
    for version, volume in [(1, "7"), (1, "9"), (2, "10")]:
        identity[0] = version
        item = {"material_code": "ITEM"}
        vs.read_plan_references(None, [item], {"item": [None, volume]}, full_catalog=True)
        assert item["v4_lookup"] == [str(version), volume]
    assert len(calls) == 2


def test_excel_text_and_formula_results_survive_fast_writers():
    xml = (b'<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
           b'<si><t xml:space="preserve">  A &amp; B&#13; </t></si><si><t/></si>'
           b'<si><r><t>rich</t></r><r><t>text</t></r></si><si><t>_x005F_code</t></si></sst>')
    assert import_excel._strings(xml) == read_string_table(BytesIO(xml))
    wb = Workbook()
    values = {"A1": 1.25, "A2": True, "A3": "a<b & c", "A4": None, "A5": False}
    for ref in values:
        wb.active[ref] = "=1+2"
    result = cached_book(wb, {"xl/worksheets/sheet1.xml": values})
    book = load_workbook(BytesIO(result), data_only=True)
    assert {ref: book.active[ref].value for ref in values} == values
    formulas = load_workbook(BytesIO(result))
    assert all(formulas.active[ref].value == "=1+2" for ref in values)
