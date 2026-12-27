"""User storage and session management.

Provides a UserStore class for managing users and sessions with JSON persistence.
A module-level default store is provided for backward compatibility.
"""

import json
import secrets
from datetime import UTC, datetime
from pathlib import Path as SyncPath
from typing import Self

from anyio import Path, to_thread

from .models import HashedPassword, Password, Role, SessionId, User
from .password import create_password_hash, hash_password, needs_rehash, verify_password
from .tokens import API_TOKEN_TTL_SECONDS, DEFAULT_REVOCATION_PATH, DEFAULT_SECRET_PATH, TokenSigner

DEFAULT_USER_DATA_PATH = SyncPath(__file__).parents[1] / ".yak-shears-users.json"

_DUMMY_SALT = secrets.token_hex(32)
_DUMMY_HASH = hash_password(Password(secrets.token_hex(16)), _DUMMY_SALT)


class UserStore:
    """Manages user accounts and sessions with JSON file persistence."""

    def __init__(self, data_path: SyncPath | None = None) -> None:
        self._data_path = Path(data_path) if data_path else Path(DEFAULT_USER_DATA_PATH)
        self._users: dict[str, User] = {}
        self._email_to_user_id: dict[str, str] = {}
        self._data_mtime: float = 0.0
        directory = SyncPath(self._data_path).parent
        self._signer = TokenSigner(
            secret_path=directory / DEFAULT_SECRET_PATH.name,
            revocation_path=directory / DEFAULT_REVOCATION_PATH.name,
        )

    @classmethod
    def load_sync(cls, data_path: SyncPath | None = None) -> Self:
        """Load store synchronously (for module initialization).

        Returns:
            Initialized UserStore instance with data loaded from disk if available.
        """
        store = cls(data_path)
        store._reload_if_changed()
        return store

    def _reload_if_changed(self) -> None:
        """Reload from disk if the file's mtime moved since the last load.

        The `yak-shears-users` CLI runs as a separate process from the server and
        writes this file directly, so the server's in-memory copy goes stale after
        every CLI create/delete until this catches up (previously required a
        service restart). Every session check runs through here, so a user the CLI
        deleted stops authorizing on the next request rather than at the next login.
        """
        sync_path = SyncPath(self._data_path)
        try:
            mtime = sync_path.stat().st_mtime
        except OSError:
            return
        if mtime == self._data_mtime:
            return
        try:
            data = json.loads(sync_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        self._users = data.get("users", {})
        for user in self._users.values():
            user.setdefault("role", "owner")
        self._email_to_user_id = data.get("email_to_user_id", {})
        self._data_mtime = mtime

    async def _save(self) -> None:
        """Save users to disk."""
        data = {
            "users": self._users,
            "email_to_user_id": self._email_to_user_id,
        }
        await self._data_path.write_text(json.dumps(data, indent=2))
        await self._data_path.chmod(0o600)
        self._data_mtime = (await self._data_path.stat()).st_mtime

    # -------------------------------------------------------------------------
    # User Management

    async def create_user(self, email: str, display_name: str, password: Password, role: Role = "owner") -> User:
        """Create a new user with email and password.

        Returns:
            Newly created User dict.

        Raises:
            ValueError: If email, display_name, or password is empty/whitespace,
                       or if email is already taken.
        """
        if not email.strip():
            raise ValueError("Email cannot be empty or whitespace-only")

        if not display_name.strip():
            raise ValueError("Display name cannot be empty or whitespace-only")

        if not password.strip():
            raise ValueError("Password cannot be empty or whitespace-only")

        self._reload_if_changed()
        if email in self._email_to_user_id:
            msg = f"Email {email} is already taken"
            raise ValueError(msg)

        user_id = secrets.token_hex(16)
        salt, password_hash = create_password_hash(password)
        now = datetime.now(tz=UTC).isoformat()

        user: User = {
            "id": user_id,
            "email": email,
            "display_name": display_name,
            "role": role,
            "password_hash": password_hash,
            "salt": salt,
            "created_at": now,
            "last_login": None,
        }

        self._users[user_id] = user
        self._email_to_user_id[email] = user_id
        await self._save()
        return user

    async def authenticate_user(self, email: str, password: Password) -> User | None:
        """Authenticate a user with email and password.

        Returns:
            User dict if authentication successful, None otherwise.
        """
        self._reload_if_changed()
        user = self.get_user_by_email(email)
        if not user:
            await to_thread.run_sync(verify_password, password, _DUMMY_SALT, _DUMMY_HASH)
            return None

        stored = HashedPassword(user["password_hash"])
        if await to_thread.run_sync(verify_password, password, user["salt"], stored):
            if needs_rehash(stored):
                user["password_hash"] = hash_password(password, user["salt"])
            user["last_login"] = datetime.now(tz=UTC).isoformat()
            await self._save()
            return user

        return None

    def get_user_by_email(self, email: str) -> User | None:
        """Get a user by email address.

        Returns:
            User dict if found, None otherwise.
        """
        if email not in self._email_to_user_id:
            return None
        user_id = self._email_to_user_id[email]
        return self._users.get(user_id)

    def get_user_by_id(self, user_id: str) -> User | None:
        """Get a user by ID.

        Returns:
            User dict if found, None otherwise.
        """
        return self._users.get(user_id)

    def list_all_users(self) -> list[User]:
        """Get a list of all users.

        Returns:
            List of all User dicts.
        """
        return list(self._users.values())

    async def delete_user(self, email: str) -> bool:
        """Delete a user by email.

        Returns:
            True if user was deleted, False if user not found.
        """
        self._reload_if_changed()
        if email not in self._email_to_user_id:
            return False

        user_id = self._email_to_user_id[email]

        del self._users[user_id]
        del self._email_to_user_id[email]
        await self._save()
        return True

    # -------------------------------------------------------------------------
    # Session Management

    def create_session(self, user_id: str) -> SessionId:
        """Create a session for a user.

        Returns:
            Signed session token carrying its own expiry.
        """
        return self._signer.issue(user_id)

    def create_api_token(self, user_id: str) -> SessionId:
        """Create a long-lived bearer token for a native client.

        Returns:
            Signed token, verified and revoked exactly like a session token.
        """
        return self._signer.issue(user_id, ttl_seconds=API_TOKEN_TTL_SECONDS)

    def delete_session(self, session_id: str) -> None:
        """Revoke a session token until its expiry passes."""
        self._signer.revoke(session_id)

    def get_user_id_from_session(self, session_id: str) -> str | None:
        """Get the user ID from a session token.

        Returns:
            User ID when the token verifies and still names an existing user.
        """
        user_id = self._signer.verify(session_id)
        self._reload_if_changed()
        return user_id if user_id in self._users else None

    # -------------------------------------------------------------------------
    # Testing helpers

    def clear(self) -> None:
        """Clear all users and sessions (for testing)."""
        self._users.clear()
        self._email_to_user_id.clear()
        self._signer.rotate()


# -----------------------------------------------------------------------------
# Default store instance (for backward compatibility)

_default_store = UserStore.load_sync()


# Module-level functions that delegate to default store
async def create_user(email: str, display_name: str, password: Password, role: Role = "owner") -> User:
    """Create a new user with email and password.

    Returns:
        Newly created User dict.
    """
    return await _default_store.create_user(email, display_name, password, role)


async def authenticate_user(email: str, password: Password) -> User | None:
    """Authenticate a user with email and password.

    Returns:
        User dict if authentication successful, None otherwise.
    """
    return await _default_store.authenticate_user(email, password)


def get_user_by_email(email: str) -> User | None:
    """Get a user by email address.

    Returns:
        User dict if found, None otherwise.
    """
    return _default_store.get_user_by_email(email)


def get_user_by_id(user_id: str) -> User | None:
    """Get a user by ID.

    Returns:
        User dict if found, None otherwise.
    """
    return _default_store.get_user_by_id(user_id)


def list_all_users() -> list[User]:
    """Get a list of all users.

    Returns:
        List of all User dicts.
    """
    return _default_store.list_all_users()


async def delete_user(email: str) -> bool:
    """Delete a user by email.

    Returns:
        True if user was deleted, False if user not found.
    """
    return await _default_store.delete_user(email)


def create_session(user_id: str) -> SessionId:
    """Create a session for a user.

    Returns:
        New session ID.
    """
    return _default_store.create_session(user_id)


def create_api_token(user_id: str) -> SessionId:
    """Create a long-lived bearer token for a native client.

    Returns:
        Signed bearer token.
    """
    return _default_store.create_api_token(user_id)


def delete_session(session_id: str) -> None:
    """Delete a session."""
    _default_store.delete_session(session_id)


def get_user_id_from_session(session_id: str) -> str | None:
    """Get the user ID from a session.

    Returns:
        User ID if session exists, None otherwise.
    """
    return _default_store.get_user_id_from_session(session_id)


def _get_default_store() -> UserStore:
    """Get the default store instance (for testing).

    Returns:
        The module-level default UserStore instance.
    """
    return _default_store


def _set_default_store(store: UserStore) -> None:
    """Set the default store instance (for testing)."""
    global _default_store  # noqa: PLW0603
    _default_store = store
