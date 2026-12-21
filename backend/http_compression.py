"""HTTP compression for built assets and large plan responses."""
import gzip
import mimetypes

from fastapi.routing import APIRoute
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import Scope


def accepted_encodings(header: str, supported=('br', 'gzip')) -> list[str]:
    weights = {}
    for entry in header.lower().split(','):
        name, *params = entry.strip().split(';')
        quality = 1.0
        for param in params:
            key, _, value = param.strip().partition('=')
            if key.strip() == 'q':
                try:
                    quality = float(value)
                except ValueError:
                    quality = 0
        weights[name.strip()] = quality if 0 <= quality <= 1 else 0
    choices = {name: weights.get(name, weights.get('*', 0)) for name in supported}
    choices['identity'] = weights.get('identity', 0)
    ordered = [name for name, weight in sorted(choices.items(), key=lambda entry: -entry[1]) if weight > 0]
    if 'identity' not in weights and weights.get('*') != 0:
        ordered.append('identity')
    return ordered


class PlanReadRoute(APIRoute):
    def get_route_handler(self):
        handle = super().get_route_handler()

        async def respond(request: Request) -> Response:
            # A table receipt can confirm a write. Never reject its encoding after commit.
            encodings = accepted_encodings(','.join(request.headers.getlist('accept-encoding')), ('gzip',))
            if not encodings:
                return Response(status_code=406, headers={'Vary': 'Accept-Encoding'})
            response = await handle(request)
            if response.status_code != 200 or (len(response.body) < 8192 and 'identity' in encodings):
                return response
            response.headers.add_vary_header('Accept-Encoding')
            if encodings[0] == 'gzip':
                body = await run_in_threadpool(gzip.compress, response.body, compresslevel=3, mtime=0)
                response.body = body
                response.headers['Content-Length'] = str(len(body))
                response.headers['Content-Encoding'] = 'gzip'
            return response

        return respond


class BuildAssets(StaticFiles):
    async def get_response(self, path: str, scope: Scope) -> Response:
        original = await super().get_response(path, scope)
        if not path.endswith(('.js', '.css', '.svg')):
            return original
        for encoding in accepted_encodings(','.join(Headers(scope=scope).getlist('accept-encoding'))):
            if encoding == 'identity':
                original.headers['Vary'] = 'Accept-Encoding'
                return original
            suffix = '.br' if encoding == 'br' else '.gz'
            try:
                response = await super().get_response(path + suffix, scope)
            except HTTPException as exc:
                if exc.status_code != 404:
                    raise
                continue
            response.headers['Content-Encoding'] = encoding
            if response.status_code != 304:
                response.headers['Content-Type'] = mimetypes.guess_type(path)[0] or 'application/octet-stream'
            response.headers['Vary'] = 'Accept-Encoding'
            return response
        return Response(status_code=406, headers={'Vary': 'Accept-Encoding'})
