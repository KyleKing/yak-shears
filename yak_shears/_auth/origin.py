"""Cross-site request forgery defence for state-changing requests."""

from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from .middleware import API_PATH_PREFIX

_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def _declared_host(headers: Headers) -> str | None:
    if (origin := headers.get("origin")) is not None:
        return urlsplit(origin).netloc
    if referer := headers.get("referer"):
        return urlsplit(referer).netloc
    return None


class OriginCheckMiddleware:
    """Refuse unsafe requests whose Origin (or Referer) is not the host being served.

    A request declaring neither is refused, so a browser that omits both fails closed.
    An API request carrying no cookie has no ambient credential to forge, so native clients pass.
    """

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] in _SAFE_METHODS:
            await self._app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        if scope["path"].startswith(API_PATH_PREFIX) and "cookie" not in headers:
            await self._app(scope, receive, send)
            return
        declared = _declared_host(headers)
        if declared and declared == headers.get("host"):
            await self._app(scope, receive, send)
            return

        await PlainTextResponse("Cross-origin request refused", status_code=403)(scope, receive, send)
