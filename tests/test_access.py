"""Whole-app tests: sessions, cross-origin refusal, and what each role can reach."""

import re
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from unittest.mock import patch

import pytest
import pytest_asyncio
from freezegun import freeze_time
from starlette.testclient import TestClient

from yak_shears._auth.tokens import SESSION_TTL_SECONDS
from yak_shears._yak.services import yak_lease
from yak_shears.cli import main
from yak_shears.server._routes import ROUTES, create_app

from .conftest import SAMPLE_USER_EMAIL, SAMPLE_USER_PASSWORD, set_yak_shears_dir

ORIGIN = "http://testserver"
SAME_ORIGIN = {"Origin": ORIGIN}
GUEST_EMAIL = "spouse@example.com"
GUEST_PASSWORD = "guest-pass-123"  # noqa: S105

GROCERIES = f"""---
type: list
name: Groceries
shared_with: [{GUEST_EMAIL}]
---

- [ ] milk
- [ ] eggs
"""
PRIVATE_LIST = """---
type: list
name: Private errands
---

- [ ] surprise gift
"""
OTHER_GUESTS_NOTE = "---\nshared_with: someone-else@example.com\n---\n\nnot for the spouse\n"
PRIVATE_NOTE = "# Private\n\nthe secret plan\n"


def login(client: TestClient, email: str, password: str) -> None:
    response = client.post("/auth/login", data={"email": email, "password": password}, headers=SAME_ORIGIN)
    assert response.status_code == HTTPStatus.SEE_OTHER


@pytest.fixture
def vault(tmp_path: Path) -> Iterator[Path]:
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "groceries.dj").write_text(GROCERIES, encoding="utf-8")
    (vault / "errands.dj").write_text(PRIVATE_LIST, encoding="utf-8")
    (vault / "private.dj").write_text(PRIVATE_NOTE, encoding="utf-8")
    (vault / "other.dj").write_text(OTHER_GUESTS_NOTE, encoding="utf-8")
    with set_yak_shears_dir(vault):
        yield vault


@pytest.fixture
def client(sample_user, vault) -> TestClient:
    return TestClient(create_app(), follow_redirects=False)


@pytest.fixture
def owner(client: TestClient) -> TestClient:
    login(client, SAMPLE_USER_EMAIL, SAMPLE_USER_PASSWORD)
    return client


@pytest_asyncio.fixture
async def guest(sample_user, vault) -> TestClient:
    argv = ["yak-shears-users", "create", GUEST_EMAIL, "--role", "guest", "--password", GUEST_PASSWORD]
    with patch("sys.argv", argv), patch("yak_shears.cli.log"):
        await main()
    guest_client = TestClient(create_app(), follow_redirects=False)
    login(guest_client, GUEST_EMAIL, GUEST_PASSWORD)
    return guest_client


@pytest.mark.parametrize(
    ("headers", "allowed"),
    [
        ({"Origin": ORIGIN}, True),
        ({"Origin": "https://evil.example"}, False),
        ({"Origin": "null"}, False),
        ({"Referer": f"{ORIGIN}/yaks"}, True),
        ({"Referer": "https://evil.example/yaks"}, False),
        ({}, False),
    ],
    ids=["same-origin", "cross-origin", "opaque-origin", "same-referer", "cross-referer", "no-declaration"],
)
def test_state_changing_requests_must_come_from_this_origin(owner: TestClient, headers, allowed) -> None:
    """Logout is refused unless the browser says the request came from this host."""
    session = owner.cookies["session_id"]

    response = owner.post("/auth/logout", headers=headers)

    assert (response.status_code == HTTPStatus.SEE_OTHER) is allowed
    owner.cookies.set("session_id", session)
    assert owner.get("/auth/status").json()["authenticated"] is not allowed


def test_login_is_refused_across_origins(client: TestClient) -> None:
    response = client.post(
        "/auth/login",
        data={"email": SAMPLE_USER_EMAIL, "password": SAMPLE_USER_PASSWORD},
        headers={"Origin": "https://evil.example"},
    )

    assert response.status_code == HTTPStatus.FORBIDDEN
    assert "session_id" not in client.cookies


def test_expired_and_forged_sessions_are_rejected(owner: TestClient) -> None:
    assert owner.get("/yaks").status_code == HTTPStatus.OK
    session = owner.cookies["session_id"]

    owner.cookies.set("session_id", session[:-2] + ("AA" if not session.endswith("AA") else "BB"))
    assert owner.get("/yaks").status_code == HTTPStatus.TEMPORARY_REDIRECT

    owner.cookies.set("session_id", session)
    with freeze_time(datetime.now(tz=UTC) + timedelta(seconds=SESSION_TTL_SECONDS + 60)):
        response = owner.get("/yaks")
    assert response.status_code == HTTPStatus.TEMPORARY_REDIRECT
    assert response.headers["location"].startswith("/auth/login")


@pytest.mark.parametrize(
    ("path", "status", "shown", "hidden"),
    [
        ("/yaks", HTTPStatus.OK, "groceries", "private"),
        ("/lists", HTTPStatus.OK, "Groceries", "Private errands"),
        ("/edit?yak=groceries.dj", HTTPStatus.OK, "milk", None),
        ("/edit?yak=private.dj", HTTPStatus.NOT_FOUND, None, "secret plan"),
        ("/edit?yak=other.dj", HTTPStatus.NOT_FOUND, None, "not for the spouse"),
        ("/edit?yak=missing.dj", HTTPStatus.NOT_FOUND, None, None),
        ("/edit?yak=../../etc/passwd", HTTPStatus.NOT_FOUND, None, "root:"),
        ("/search?query=secret", HTTPStatus.FORBIDDEN, None, "secret plan"),
    ],
)
def test_guest_reads_only_notes_shared_with_them(guest: TestClient, path, status, shown, hidden) -> None:
    response = guest.get(path)

    assert response.status_code == status
    assert shown is None or shown in response.text
    assert hidden is None or hidden not in response.text


def test_guest_edits_a_shared_note_but_not_its_sharing(guest: TestClient, vault: Path) -> None:
    shared = vault / "groceries.dj"
    lease = yak_lease(GROCERIES)

    edited = GROCERIES + "- [ ] bread\n"
    saved = guest.post("/edit?yak=groceries.dj", data={"content": edited, "lease": lease}, headers=SAME_ORIGIN)
    assert saved.status_code == HTTPStatus.OK
    assert shared.read_text(encoding="utf-8") == edited

    unshared = edited.replace(f"shared_with: [{GUEST_EMAIL}]", "shared_with: [spouse@example.com, a@b.c]")
    refused = guest.post(
        "/edit?yak=groceries.dj", data={"content": unshared, "lease": yak_lease(edited)}, headers=SAME_ORIGIN
    )
    assert refused.status_code == HTTPStatus.FORBIDDEN
    assert shared.read_text(encoding="utf-8") == edited


def test_guest_ticks_a_shared_list_item_and_nothing_else(guest: TestClient, vault: Path) -> None:
    ticked = guest.post(
        "/lists/toggle",
        data={"path": "groceries.dj", "ordinal": "0", "lease": yak_lease(GROCERIES)},
        headers=SAME_ORIGIN,
    )
    assert ticked.status_code == HTTPStatus.SEE_OTHER
    assert "- [x] milk" in (vault / "groceries.dj").read_text(encoding="utf-8")

    refused = guest.post(
        "/lists/toggle",
        data={"path": "errands.dj", "ordinal": "0", "lease": yak_lease(PRIVATE_LIST)},
        headers=SAME_ORIGIN,
    )
    assert refused.status_code == HTTPStatus.NOT_FOUND
    assert (vault / "errands.dj").read_text(encoding="utf-8") == PRIVATE_LIST

    overwritten = guest.post(
        "/edit?yak=private.dj", data={"content": "pwned", "lease": yak_lease(PRIVATE_NOTE)}, headers=SAME_ORIGIN
    )
    assert overwritten.status_code == HTTPStatus.NOT_FOUND
    assert (vault / "private.dj").read_text(encoding="utf-8") == PRIVATE_NOTE


GUEST_ROUTES = {"/yaks", "/lists", "/lists/toggle", "/edit"}
PUBLIC_ROUTES = {"/", "/favicon.ico"}
CREDENTIAL_EXCHANGE = ("POST", "/api/v1/token")
OWNER_ONLY_ROUTES = [
    (re.sub(r"\{\w+(:\w+)?\}", "x", route.path), min((route.methods or {"GET"}) - {"HEAD", "OPTIONS"}))
    for route in ROUTES
    if route.path not in GUEST_ROUTES | PUBLIC_ROUTES
    and not route.path.startswith("/auth/")
]
OWNER_ONLY_ROUTES.remove((CREDENTIAL_EXCHANGE[1], CREDENTIAL_EXCHANGE[0]))


@pytest.mark.parametrize(("path", "method"), OWNER_ONLY_ROUTES, ids=[f"{m} {p}" for p, m in OWNER_ONLY_ROUTES])
def test_every_route_is_owner_only_unless_listed_for_guests(
    guest: TestClient, owner: TestClient, path: str, method: str
) -> None:
    assert guest.request(method, path, headers=SAME_ORIGIN).status_code == HTTPStatus.FORBIDDEN
    assert owner.request(method, path, headers=SAME_ORIGIN).status_code != HTTPStatus.FORBIDDEN


def test_guest_cannot_trade_credentials_for_a_sync_token(guest: TestClient) -> None:
    refused = guest.post(
        "/api/v1/token", json={"email": GUEST_EMAIL, "password": GUEST_PASSWORD}, headers=SAME_ORIGIN
    )
    assert refused.status_code == HTTPStatus.FORBIDDEN
