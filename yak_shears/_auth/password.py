"""Password management utilities for authentication."""

import hashlib
import secrets

from .models import HashedPassword, Password

PBKDF2_ITERATIONS = 600_000
_LEGACY_ITERATIONS = 100_000
_SCHEME_PREFIX = "pbkdf2_sha256$"


def generate_salt() -> str:
    """Generate a random salt for password hashing.

    Returns:
        str: A randomly generated salt as a hex string
    """
    return secrets.token_hex(32)


def _derive(password: Password, salt: str, iterations: int) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt), iterations).hex()


def _parse_hash(stored: HashedPassword) -> tuple[int, str]:
    """Split a stored hash into its iteration count and digest.

    A bare hex digest predates the scheme prefix and was always 100000 iterations.
    """
    if stored.startswith(_SCHEME_PREFIX):
        _, iterations, digest = stored.split("$")
        return int(iterations), digest
    return _LEGACY_ITERATIONS, stored


def hash_password(password: Password, salt: str) -> HashedPassword:
    """Hash a password with a salt using PBKDF2-HMAC-SHA256.

    Args:
        password: The plain text password to hash
        salt: The salt to use for hashing

    Returns:
        str: The scheme, iteration count, and digest joined by `$`
    """
    digest = _derive(password, salt, PBKDF2_ITERATIONS)
    return HashedPassword(f"{_SCHEME_PREFIX}{PBKDF2_ITERATIONS}${digest}")


def verify_password(password: Password, salt: str, hashed_password: HashedPassword) -> bool:
    """Verify a password against a stored hash, whatever iteration count produced it.

    Args:
        password: The plain text password to verify
        salt: The salt used for the original hash
        hashed_password: The stored password hash

    Returns:
        bool: True if the password is correct, False otherwise
    """
    iterations, digest = _parse_hash(hashed_password)
    return secrets.compare_digest(_derive(password, salt, iterations), digest)


def needs_rehash(hashed_password: HashedPassword) -> bool:
    """Whether the hash was made with fewer iterations than `PBKDF2_ITERATIONS`."""
    return _parse_hash(hashed_password)[0] < PBKDF2_ITERATIONS


def create_password_hash(password: Password) -> tuple[str, HashedPassword]:
    """Create a salt and hash for a new password.

    Args:
        password: The plain text password

    Returns:
        Tuple[str, HashedPassword]: A tuple of (salt, hash) both as hex strings
    """
    salt = generate_salt()
    password_hash = hash_password(password, salt)
    return salt, password_hash
