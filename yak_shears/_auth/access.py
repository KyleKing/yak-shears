"""Route authorization: every handler calls `authorize` before touching the vault."""

from http import HTTPStatus

from starlette.exceptions import HTTPException
from starlette.requests import Request

from yak_shears._yak.services import get_yak_dir
from yak_shears._yak.sharing import note_is_shared_with

from .models import User


async def authorize(request: Request, *, note: str | None = None, listing: bool = False) -> User:
    """Return the signed-in user, or raise when their role does not reach this route.

    Owner-only unless the caller opts a guest in. `note` admits a guest to that one
    vault path when its frontmatter shares it with them (answered as not found, so a
    path's existence stays private). `listing` admits a guest to a page that must
    itself show only notes shared with them.

    Raises:
        HTTPException: 403 when the user may not use the route, 404 when a guest asks
            for a note not shared with them.
    """
    user: User | None = getattr(request.state, "user", None)
    if user is None:
        raise HTTPException(HTTPStatus.FORBIDDEN)
    if user["role"] == "owner" or listing:
        return user
    if note is None:
        raise HTTPException(HTTPStatus.FORBIDDEN)
    if not await note_is_shared_with(await get_yak_dir(), note, user["email"]):
        raise HTTPException(HTTPStatus.NOT_FOUND)
    return user
