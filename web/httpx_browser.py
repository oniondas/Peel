"""The slice of httpx that Peel uses, over the browser's fetch.

The hosted site runs Peel inside Pyodide, where sockets don't exist. This
module is installed as `httpx` there, so the gateway and providers run
unchanged and every request goes straight from the visitor's browser to the
provider they picked.
"""

from __future__ import annotations

import asyncio
import json as _json
from urllib.parse import urlencode

from pyodide.http import pyfetch


class HTTPError(Exception):
    pass


class TransportError(HTTPError):
    pass


class TimeoutException(TransportError):
    pass


class Timeout:
    def __init__(self, timeout: float | None = None, **kw):
        self.seconds = timeout


class Headers(dict):
    def get(self, key, default=None):
        return super().get(str(key).lower(), default)


class Request:
    def __init__(self, method: str, url: str):
        self.method, self.url = method, url


class Response:
    def __init__(self, status_code: int, text: str = "", headers: dict | None = None, request=None, json=None):
        self.status_code = status_code
        self.text = _json.dumps(json) if json is not None else text
        self.headers = Headers({k.lower(): v for k, v in (headers or {}).items()})
        self.request = request

    @property
    def content(self) -> bytes:
        return self.text.encode()

    def json(self):
        return _json.loads(self.text)

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise HTTPError(f"HTTP {self.status_code}")


class AsyncBaseTransport:  # only referenced by dev tools
    pass


AsyncHTTPTransport = MockTransport = AsyncBaseTransport


class AsyncClient:
    def __init__(self, *a, **kw):
        pass

    async def request(self, method: str, url: str, *, params=None, json=None, headers=None, timeout=None) -> Response:
        if params:
            url = url + ("&" if "?" in url else "?") + urlencode(params)
        h = dict(headers or {})
        kw = {"method": method, "headers": h}
        if json is not None:
            h.setdefault("Content-Type", "application/json")
            kw["body"] = _json.dumps(json)
        secs = timeout.seconds if isinstance(timeout, Timeout) else timeout

        async def go() -> Response:
            r = await pyfetch(url, **kw)
            text = await r.string()
            return Response(r.status, text, dict(r.headers), Request(method, url))

        try:
            return await (asyncio.wait_for(go(), secs) if secs else go())
        except asyncio.TimeoutError as e:
            raise TimeoutException(f"{method} timed out after {secs}s") from e
        except Exception as e:  # fetch rejects on network or CORS failure
            if isinstance(e, HTTPError):
                raise
            raise TransportError(f"{type(e).__name__}: {e}") from e

    async def get(self, url, **kw):
        return await self.request("GET", url, **kw)

    async def post(self, url, **kw):
        return await self.request("POST", url, **kw)

    async def aclose(self):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        pass
