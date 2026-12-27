"""Authentication middleware for Starlette applications."""

import re
from warnings import catch_warnings, filterwarnings

from beartype.roar import BeartypeDecorHintPep585DeprecationWarning
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response
from starlette.types import Receive, Scope, Send

from . import handlers  # for test mocking
from .models import HashedPassword, User

# A client of these paths is a program, which wants a status it can act on rather
# than a login page to follow.
API_PATH_PREFIX = "/api/v1/"

# Ignore deprecation warnings only from specific starlette types
# https://beartype.readthedocs.io/en/latest/api_roar/#pep-585-deprecations
with catch_warnings():
    filterwarnings("ignore", category=BeartypeDecorHintPep585DeprecationWarning)

    from starlette.middleware.base import RequestResponseEndpoint
    from starlette.types import ASGIApp

    class AuthMiddleware(BaseHTTPMiddleware):
        """Middleware for handling authentication."""

        def __init__(self, app: ASGIApp, public_paths: set[str]) -> None:
            """Initialize the middleware.

            Args:
                app: The ASGI application
                public_paths: Paths that do not require authentication specified with regular expressions
            """
            super().__init__(app)
            if any(not pth.startswith("^") for pth in public_paths):
                msg = f"Public paths must be regular expressions and start with '^'. Found: {public_paths}"
                raise ValueError(msg)
            self.public_path_matchers = {re.compile(pth) for pth in public_paths}

        async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
            """Process the request through the middleware.

            Args:
                request: The incoming request
                call_next: The next request handler in the chain

            Returns:
                Response: The response
            """
            if any(pth.match(request.url.path) for pth in self.public_path_matchers):
                return await call_next(request)
            if user := handlers.get_user_from_session(request):
                request.state.user = user
                return await call_next(request)
            if request.url.path.startswith(API_PATH_PREFIX):
                return JSONResponse(
                    {"error": "Authentication required"},
                    status_code=401,
                    headers={"WWW-Authenticate": "Bearer"},
                )
            return RedirectResponse(url=f"/auth/login?redirect={request.url.path}")


LOCAL_OWNER: User = {
    "id": "local",
    "email": "local@localhost",
    "display_name": "Local",
    "role": "owner",
    "password_hash": HashedPassword(""),
    "salt": "",
    "created_at": "",
    "last_login": None,
}


class LocalOwnerMiddleware:
    """Treat every request as the owner. For `--no-auth` development and tests only."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            scope.setdefault("state", {})["user"] = LOCAL_OWNER
        await self._app(scope, receive, send)
