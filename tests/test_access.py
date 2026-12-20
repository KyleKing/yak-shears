"""Whole-app tests: sessions, cross-origin refusal, and what each role can reach."""

from collections.abc import Iterator
from http import HTTPStatus

import pytest
from starlette.testclient import TestClient

from yak_shears.server._routes import create_app

from .conftest import SAMPLE_USER_EMAIL, SAMPLE_USER_PASSWORD, set_yak_shears_dir

ORIGIN = "http://testserver"


SAME_ORIGIN = {"Origin": ORIGIN}


def login(client: TestClient, email: str, password: str) -> None:
    response = client.post("/auth/login", data={"email": email, "password": password}, headers=SAME_ORIGIN)
    assert response.status_code == HTTPStatus.SEE_OTHER


@pytest.fixture
def client(tmp_path, sample_user) -> Iterator[TestClient]:
    vault = tmp_path / "vault"
    vault.mkdir()
    with set_yak_shears_dir(vault):
        yield TestClient(create_app(), follow_redirects=False)


@pytest.fixture
def owner(client: TestClient) -> TestClient:
    login(client, SAMPLE_USER_EMAIL, SAMPLE_USER_PASSWORD)
    return client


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
