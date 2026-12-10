import gzip

from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from backend.http_compression import BuildAssets, PlanReadRoute


def test_built_assets_negotiate_encoding_and_validate_the_selected_representation(tmp_path):
    source = b"export const version = 'Plan Review';" * 120
    (tmp_path / 'app.js').write_bytes(source)
    compressed = gzip.compress(source)
    (tmp_path / 'app.js.gz').write_bytes(compressed)
    # The HEAD request only needs the length and ETag of the Brotli representation.
    (tmp_path / 'app.js.br').write_bytes(b'br')
    (tmp_path / 'old.css').write_text('body{}', encoding='utf-8')
    app = FastAPI()
    app.mount('/assets', BuildAssets(directory=tmp_path))
    with TestClient(app) as client:
        url = '/assets/app.js'
        head = client.head(url, headers={'Accept-Encoding': 'gzip, br'})
        assert head.headers['content-encoding'] == 'br'
        assert head.headers['content-length'] == '2'
        response = client.get(url, headers={'Accept-Encoding': 'gzip;q=1, br;q=0.5'})
        assert response.content == source
        assert response.headers['content-encoding'] == 'gzip'
        assert response.headers['content-length'] == str(len(compressed))
        assert 'javascript' in response.headers['content-type']
        assert response.headers['vary'] == 'Accept-Encoding'
        etag = response.headers['etag']
        assert etag != head.headers['etag']
        cached = client.get(url, headers={'If-None-Match': etag, 'Accept-Encoding': 'gzip'})
        assert cached.status_code == 304 and cached.headers['vary'] == 'Accept-Encoding'
        plain = client.get(url, headers={'If-None-Match': etag, 'Accept-Encoding': 'br;q=0,gzip;q=0'})
        assert plain.status_code == 200 and plain.content == source
        assert 'content-encoding' not in plain.headers
        assert client.get('/assets/old.css', headers={'Accept-Encoding': 'br, gzip'}).text == 'body{}'
        assert client.get('/assets/old.css', headers={'Accept-Encoding': 'br, identity;q=0'}).status_code == 406
        assert client.get('/assets/missing.js').status_code == 404


def test_large_plan_reads_compress_without_altering_the_json():
    app = FastAPI()
    reads = APIRouter(route_class=PlanReadRoute)
    rows = [{'material_code': 'DEMO-001', 'decision': 'APPROVED'}] * 300

    @reads.get('/rows')
    def read_rows(count: int = 300):
        return rows[:count]

    app.include_router(reads)
    with TestClient(app) as client:
        zipped = client.get('/rows', headers={'Accept-Encoding': 'gzip'})
        plain = client.get('/rows', headers={'Accept-Encoding': 'br, gzip;q=0'})
        assert zipped.headers['content-encoding'] == 'gzip'
        assert zipped.json() == plain.json() == rows
        assert int(zipped.headers['content-length']) < int(plain.headers['content-length'])
        assert plain.headers['vary'] == 'Accept-Encoding' and 'content-encoding' not in plain.headers
        assert 'content-encoding' not in client.get('/rows?count=1').headers
