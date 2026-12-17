"""Synthetic fixtures only. Verify transport and selective reads against the full XLSX."""
from gzip import compress
from hashlib import sha256
from io import BytesIO
from types import SimpleNamespace
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from openpyxl import load_workbook

from backend import import_excel, import_transfer as wire
from test_api import clients, P
from test_v4_1217 import create_v4_draft


def compact():
    buf = BytesIO()
    with ZipFile(buf, "w", ZIP_DEFLATED) as z:
        z.writestr("xl/styles.xml", b"style data")
        for name in sorted(wire.MEMBERS):
            xml = b"<sheet>" + b"".join(
                f'<row r="{n}"><c r="A{n}"><v>{n}</v></c></row>'.encode() for n in range(1, 2001)
            ) + b"</sheet>"
            z.writestr(name, xml)
        z.writestr("xl/worksheets/sheet1.xml", b"test")
    original = buf.getvalue()
    meta = b"PRU1" + sha256(original).digest()
    body = b""
    pos = 0
    with ZipFile(buf) as z:
        for name in sorted(wire.MEMBERS):
            entry = z.getinfo(name)
            start = entry.header_offset + len(entry.FileHeader())
            xml = z.read(name)
            blocks = xml.split(wire.MARKER)
            encoded = compress(b"\0".join([blocks[0]] + [
                line.replace(str(i).encode() + b'"', b"\1") for i, line in enumerate(blocks[1:], 1)
            ]))
            meta += wire.PART.pack(start, entry.compress_size, len(encoded), sha256(xml).digest())
            body += original[pos:start] + encoded
            pos = start + entry.compress_size
    return original, meta + body + original[pos:]


def test_transport_preserves_every_entry_and_provenance():
    original, payload = compact()
    recovered, client_hash = wire.restore_upload(payload)
    assert client_hash == sha256(original).hexdigest()
    with ZipFile(BytesIO(original)) as a, ZipFile(BytesIO(recovered)) as b:
        assert a.namelist() == b.namelist()
        assert all(a.read(n) == b.read(n) for n in a.namelist())


def test_bad_streams_cannot_reach_the_import_queue(clients):
    _, payload = compact()
    for pos in (0, 36, 44, 58, 114, len(payload) // 2):
        bad = bytearray(payload)
        bad[pos] ^= 0x40
        with pytest.raises(ValueError):
            wire.restore_upload(bytes(bad))
    planner = clients[0]
    _, _, path = create_v4_draft(planner)
    draft = planner.get(P + path).json()
    response = planner.post(P + "/imports", files={"file": ("sample.xlsx", payload[:-32], wire.MEDIA)},
                            data={"kind": "plan", "version_id": draft["id"], "warehouse": "UK_MAIN"})
    assert response.status_code == 415


def test_catalog_projection_checks_all_rows_and_preserves_caches_and_blanks():
    rows = (b'<row r="1"><c r="A1"/></row>' + b"".join(
        (f'<row r="{i}"><c r="A{i}" s="1" t="s"><v>0</v></c><c r="B{i}"/>'
         f'<c r="M{i}"><v>12.5</v></c><c r="N{i}"><f>M{i}*2</f><v>25</v></c></row>').encode()
        for i in range(2, 1000)
    ) + b'<row r="1000"><c r="A1000" t="s"><v>1</v></c><c r="M1000"/><c r="N1000"><v>0</v></c></row>')
    data = b"<sheetData>" + rows + b"</sheetData>"
    ws = SimpleNamespace(max_row=1000, max_column=14, _shared_strings=["0001", "demo"],
                         _get_source=lambda: BytesIO(data), parent=SimpleNamespace(data_only=True, _date_formats=set()))
    projected = import_excel.catalog_rows(ws, 13, 14)
    assert len(projected) == 999
    assert (projected[0][0], *projected[0][-2:]) == ("0001", 12.5, 25)
    assert (projected[-1][0], *projected[-1][-2:]) == ("demo", None, 0)
    # A nonstandard cell near the end causes a full fallback, never a partial read.
    ws._get_source = lambda: BytesIO(data.replace(b'<c r="M1000"/>', b'<c t="inlineStr"><is/></c>'))
    ws.iter_rows = lambda **kwargs: ["fallback"]
    assert import_excel.catalog_rows(ws, 13, 14) == ["fallback"]


def test_plan_books_read_shared_text_once_and_keep_both_views():
    from openpyxl import Workbook
    from test_export_layout import workbook_bytes
    book = Workbook()
    book.active["A1"] = "示例"
    book.active["A2"] = "=1+2"
    blob = workbook_bytes(book)
    first, second = import_excel.plan_books(blob)
    try:
        for wb, data_only in ((first, True), (second, False)):
            baseline = load_workbook(BytesIO(blob), read_only=True, data_only=data_only)
            assert list(wb.active.values) == list(baseline.active.values)
            baseline.close()
    finally:
        first.close()
        second.close()
