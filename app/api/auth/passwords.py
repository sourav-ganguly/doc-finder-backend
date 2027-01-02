"""Hash new passwords with Argon2id and upgrade legacy bcrypt on login."""

import secrets

import bcrypt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

_hasher = PasswordHasher()
_dummy_hash = _hasher.hash(secrets.token_urlsafe())


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, stored_hash: str | None) -> tuple[bool, str | None]:
    """Return whether the password matched and an optional replacement hash."""
    if stored_hash and stored_hash.startswith(("$2a$", "$2b$", "$2y$")):
        try:
            # bcrypt 5 rejects inputs over 72 bytes rather than truncating them.
            valid = bcrypt.checkpw(password.encode(), stored_hash.encode())
        except ValueError:
            return False, None
        return (True, hash_password(password)) if valid else (False, None)

    # Missing users should incur the same verification cost as Argon2 accounts.
    try:
        _hasher.verify(stored_hash or _dummy_hash, password)
    except (InvalidHashError, VerificationError):
        return False, None

    if not stored_hash:
        return False, None
    if _hasher.check_needs_rehash(stored_hash):
        return True, hash_password(password)
    return True, None
