from http import HTTPStatus

import pytest
from starlette.applications import Starlette
from starlette.responses import Response
from starlette.routing import Route
from starlette.testclient import TestClient
from syrupy.assertion import SnapshotAssertion

from yak_shears._auth.middleware import AuthMiddleware
from yak_shears._auth.routes import PUBLIC_PATHS as AUTH_PUBLIC_PATHS
from yak_shears._auth.routes import ROUTES as AUTH_ROUTES
from yak_shears._constants import DEFAULT_REDIRECT

from .conftest import SAMPLE_USER_EMAIL, SAMPLE_USER_PASSWORD, stable_html


@pytest.fixture
def auth_app(temp_user_file) -> Starlette:
    """Create a test Starlette application with authentication.

    Returns:
        Starlette: A test Starlette application
    """
    app = Starlette(routes=AUTH_ROUTES, debug=True)
    app.add_middleware(AuthMiddleware, public_paths=AUTH_PUBLIC_PATHS)
    return app


@pytest.fixture
def auth_client(auth_app: Starlette) -> TestClient:
    """Create a TestClient for the Starlette application.

    Args:
        auth_app: The Starlette application

    Returns:
        TestClient: A test client for the application
    """
    return TestClient(auth_app, follow_redirects=False)


def post_login(client: TestClient) -> None:
    """Create a TestClient for the Starlette application.

    Args:
        client: TestClient
    """
    login_response = client.post(
        "/auth/login",
        data={"email": SAMPLE_USER_EMAIL, "password": SAMPLE_USER_PASSWORD},
    )

    assert login_response.status_code == HTTPStatus.SEE_OTHER


@pytest.mark.parametrize(
    ("email", "password", "expected_content"),
    [
        (SAMPLE_USER_EMAIL, "wrong_password", b"Invalid email or password"),
        ("nonexistent@example.com", "password", b"Invalid email or password"),
        (SAMPLE_USER_EMAIL + " ", SAMPLE_USER_PASSWORD + " ", b"Invalid email or password"),
        (None, "password", b"Email and password are required"),
        (SAMPLE_USER_EMAIL, None, b"Email and password are required"),
        ("", "password", b"Email and password are required"),
        (SAMPLE_USER_EMAIL, "", b"Email and password are required"),
    ],
    ids=[
        "Invalid Password",
        "Non-existent user",
        "Trailing spaces are preserved",
        "Missing Email",
        "Missing Password",
        "Empty Email",
        "Empty Password",
    ],
)
def test_login_errors(auth_client, sample_user, email, password, expected_content):
    """Test login POST requests with various input errors."""
    response = auth_client.post("/auth/login", data={"email": email, "password": password})

    assert response.status_code == HTTPStatus.BAD_REQUEST
    assert expected_content in response.content


def test_displayed_error(auth_client, snapshot: SnapshotAssertion):
    """Test that the error message is displayed in the login form."""
    expected_content = b"Invalid email or password"

    response = auth_client.post("/auth/login", data={"email": "...", "password": "..."})

    assert response.status_code == HTTPStatus.BAD_REQUEST
    assert expected_content in response.content
    assert stable_html(response.content) == snapshot()


def test_login_get_shows_form(auth_client, snapshot: SnapshotAssertion):
    """Test that GET /auth/login shows the login form."""
    response = auth_client.get("/auth/login")

    assert response.status_code == HTTPStatus.OK
    assert stable_html(response.content) == snapshot()


def test_login_get_when_already_logged_in(auth_client, sample_user):
    """Test that GET /auth/login redirects if already logged in."""
    post_login(auth_client)

    response = auth_client.get("/auth/login")

    # Should redirect to default page instead of showing login form
    assert response.status_code == HTTPStatus.TEMPORARY_REDIRECT
    assert response.headers["location"] == DEFAULT_REDIRECT


def test_login_method_handling(auth_client):
    """An undeclared method is refused, and HEAD is answered like GET."""
    assert auth_client.request("PATCH", "/auth/login").status_code == HTTPStatus.METHOD_NOT_ALLOWED
    assert auth_client.head("/auth/login").status_code == HTTPStatus.OK


def test_login_handles_newlines_in_input(auth_client, sample_user):
    """Test that login handles newlines in email/password input."""
    response = auth_client.post(
        "/auth/login",
        # Should still work (newlines should be stripped)
        data={"email": SAMPLE_USER_EMAIL + "\n", "password": SAMPLE_USER_PASSWORD + "\n"},
    )

    assert response.status_code == HTTPStatus.SEE_OTHER
    assert response.headers["location"] == DEFAULT_REDIRECT


def test_login_keeps_redirect(auth_client, sample_user):
    """Test that login keeps the redirect."""
    response = auth_client.post(
        "/auth/login",
        data={"email": SAMPLE_USER_EMAIL, "password": SAMPLE_USER_PASSWORD, "redirect": "/page/abc"},
    )

    assert response.status_code == HTTPStatus.SEE_OTHER
    assert response.headers["location"] == "/page/abc"


def test_logout_is_post_only_and_revokes_the_session(auth_client, sample_user):
    """A GET cannot log anyone out, and a POST ends the session for the old cookie too."""
    post_login(auth_client)
    session_cookie = auth_client.cookies["session_id"]

    assert auth_client.get("/auth/logout").status_code == HTTPStatus.METHOD_NOT_ALLOWED
    assert auth_client.get("/auth/status").json()["authenticated"] is True

    logout_response = auth_client.post("/auth/logout")

    assert logout_response.status_code == HTTPStatus.SEE_OTHER
    assert logout_response.headers["location"] == "/auth/login"
    auth_client.cookies.set("session_id", session_cookie)
    assert auth_client.get("/auth/status").json() == {"authenticated": False}


def test_logout_when_not_logged_in(auth_client):
    """Test logout when not logged in."""
    response = auth_client.post("/auth/logout")

    assert response.status_code == HTTPStatus.SEE_OTHER
    assert response.headers["location"] == "/auth/login"


def test_status_when_not_logged_in(auth_client):
    """Test /auth/status when not authenticated."""
    status_response = auth_client.get("/auth/status")

    assert status_response.status_code == HTTPStatus.OK
    assert status_response.headers["content-type"] == "application/json"
    assert status_response.json() == {"authenticated": False}


def test_status_when_logged_in(auth_client, sample_user):
    """Test /auth/status when authenticated."""
    post_login(auth_client)

    status_response = auth_client.get("/auth/status")

    assert status_response.status_code == HTTPStatus.OK
    assert status_response.headers["content-type"] == "application/json"
    data = status_response.json()
    assert data["authenticated"] is True
    assert data["email"] == SAMPLE_USER_EMAIL


def test_status_with_invalid_session(auth_client):
    """Test /auth/status with invalid session cookie."""
    auth_client.cookies.set("session_id", "invalid-session-id")

    status_response = auth_client.get("/auth/status")

    assert status_response.status_code == HTTPStatus.OK
    assert status_response.json() == {"authenticated": False}


def test_middleware_allows_public_paths(temp_user_file):
    """Test that middleware allows access to public paths."""
    app = Starlette(routes=AUTH_ROUTES)
    app.add_middleware(AuthMiddleware, public_paths=AUTH_PUBLIC_PATHS)

    client = TestClient(app, follow_redirects=False)

    # Should allow access to public paths even when not logged in
    response = client.get("/auth/login")
    assert response.status_code == HTTPStatus.OK
    status_response = client.get("/auth/status")
    assert status_response.status_code == HTTPStatus.OK
    assert status_response.json() == {"authenticated": False}


def test_middleware_redirects_unauthenticated_users(temp_user_file):
    """Test that middleware redirects unauthenticated users."""

    async def protected_endpoint(request):  # noqa: RUF029
        return Response("Protected content")

    app = Starlette(routes=[Route("/protected", endpoint=protected_endpoint), *AUTH_ROUTES])
    app.add_middleware(AuthMiddleware, public_paths=AUTH_PUBLIC_PATHS)

    client = TestClient(app, follow_redirects=False)

    response = client.get("/protected", follow_redirects=False)
    assert response.status_code == HTTPStatus.TEMPORARY_REDIRECT
    assert response.headers["location"] == "/auth/login?redirect=/protected"


def test_middleware_allows_authenticated_users(sample_user):
    """Test that middleware allows authenticated users to access protected paths."""

    async def protected_endpoint(request):  # noqa: RUF029
        return Response("Protected content")

    app = Starlette(routes=[Route("/protected", endpoint=protected_endpoint), *AUTH_ROUTES])
    app.add_middleware(AuthMiddleware, public_paths=AUTH_PUBLIC_PATHS)
    client = TestClient(app, follow_redirects=False)

    post_login(client)

    response = client.get("/protected")
    assert response.status_code == HTTPStatus.OK
    assert b"Protected content" in response.content


def test_middleware_validates_public_paths_format(temp_user_file):
    """Test that middleware raises ValueError when public paths don't start with '^'."""
    app = Starlette(routes=AUTH_ROUTES)

    with pytest.raises(ValueError, match=r"Public paths must be regular expressions and start with '\^'"):
        AuthMiddleware(app=app, public_paths={"/auth/login", "^/auth/status"})
