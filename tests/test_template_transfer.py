"""Synthetic workbook coverage for both forms of the authenticated download."""
from hashlib import sha256
from io import BytesIO
import gzip
import json
from types import SimpleNamespace
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

import pytest

from backend import reference_archive as archive, template_transfer as wire
from test_api import clients, P
from test_plan_reference import install_reference


def pack(entries, compression=ZIP_DEFLATED):
    buf = BytesIO()
    with ZipFile(buf, "w", compression) as f:
        for name, value in entries:
            f.writestr(name, value)
    return buf.getvalue()


def test_deflated_copy_reuses_stream_and_keeps_checksums():
    data = b"abc" * 10000
    name = archive.NAMES[0] + ".xml"
    for compression in (ZIP_DEFLATED, ZIP_STORED):
        raw = pack([(name, data)], compression)
        out = BytesIO()
        with ZipFile(BytesIO(raw)) as ref, ZipFile(out, "w", ZIP_DEFLATED) as dst:
            dst.writestr("first", b"1")
            entry = ref.getinfo(name)
            copied = archive._copy_deflated(raw, entry, dst, wire.TAIL[1])
            assert copied == (compression == ZIP_DEFLATED)
        with ZipFile(out) as dst:
            assert dst.testzip() is None
            if copied:
                assert dst.read(wire.TAIL[1]) == data
                assert dst.getinfo(wire.TAIL[1]).compress_size == entry.compress_size
            else:
                assert dst.namelist() == ["first"]


def test_catalog_transfer_requires_original_sheets_and_current_key(monkeypatch):
    sheet = b'<sheet><row r="1"><c r="A1"><v>123</v></c></row></sheet>'
    data = pack([(name + ".xml", sheet) for name in archive.NAMES])
    book = pack([("changed", b"plan"), (wire.TAIL[0], b"text"), (wire.TAIL[1], sheet), (wire.TAIL[2], sheet)])
    source = SimpleNamespace(archive=data, overrides=None)
    ref = {"standard": wire.SOURCE_1217}
    assert wire.transfer(book, source, ref, None) is None
    wire._pack_catalog.cache_clear()
    monkeypatch.setattr(wire, "SHEETS", (sha256(sheet).hexdigest(),) * 2)

    def decode(key):
        payload = wire.transfer(book, source, ref, key)
        end = 4 + int.from_bytes(payload[:4], "little")
        meta = json.loads(payload[4:end])
        dynamic = payload[end:end + meta["dynamic"]]
        assert meta["hash"] == sha256(dynamic).hexdigest()
        assert meta["key"] == sha256(data).hexdigest()
        assert len(payload) == end + len(dynamic) + sum(meta["sizes"])
        return meta, payload[end + len(dynamic):]

    try:
        meta, bodies = decode("outdated")
        assert len(meta["sizes"]) == 3
        assert gzip.decompress(bodies[-meta["sizes"][2]:]).split(b"\0") == [
            b"<sheet>", b"1", b'<row r="\1><c r="A\1><v>\2</v></c></row></sheet>', b"0", b"123", b""]
        cached, bodies = decode(meta["key"])
        assert cached["sizes"] == [] and not bodies
        assert wire.transfer(book, source, dict(ref, file_id="upload"), meta["key"]) is None
        assert wire.transfer(book, source, {"standard": "other"}, meta["key"]) is None
        source.overrides = {"demo": {"M": 0}}
        assert wire.transfer(book, source, ref, meta["key"]) is None
    finally:
        wire._pack_catalog.cache_clear()


@pytest.mark.parametrize("data", [b'<row r="2"/>', b'<row r="1"><v>bad', b'<row r="1">\0'])
def test_row_encoding_refuses_unexpected_format(data):
    with pytest.raises(ValueError):
        wire._pack_rows(data)


def test_negotiation_preserves_missing_data_error_and_regular_xlsx(clients):
    url = P + "/template?kind=v4&warehouse=UK_MAIN&rows=100"
    headers = {"X-Plan-Template": "1", "X-Plan-Catalog": "0" * 64}
    planner = clients[0]
    assert planner.get(url, headers=headers).status_code == 409
    install_reference()
    for request_headers in (headers, {}):
        response = planner.get(url, headers=request_headers)
        assert response.status_code == 200
        assert "spreadsheetml.sheet" in response.headers["content-type"]
        assert "no-store" in response.headers["cache-control"]
        assert "X-Plan-Catalog" in response.headers["vary"]
        assert "render;dur=" in response.headers["server-timing"]
        with ZipFile(BytesIO(response.content)) as xlsx:
            assert xlsx.testzip() is None and len(archive.sheet_paths(xlsx)) == 2
