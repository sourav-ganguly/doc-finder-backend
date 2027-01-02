from unittest.mock import patch

import bcrypt
import pytest


def test_new_passwords_are_salted_and_verified_without_truncation():
    from app.api.auth.passwords import hash_password, verify_password

    password = " 🦉" * 24 + " end "
    stored = hash_password(password)

    assert stored.startswith("$argon2id$")
    assert hash_password(password) != stored
    assert verify_password(password, stored) == (True, None)
    assert verify_password(password.rstrip(), stored) == (False, None)


def test_only_correct_legacy_password_returns_an_argon2id_upgrade():
    from app.api.auth.passwords import verify_password

    password = "old-pass"
    legacy = bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=4)).decode()

    assert verify_password("wrong", legacy) == (False, None)
    valid, upgraded = verify_password(password, legacy)
    assert valid and upgraded.startswith("$argon2id$")
    assert verify_password(password, upgraded) == (True, None)


def test_legacy_password_cannot_be_extended_past_bcrypt_byte_limit():
    from app.api.auth.passwords import verify_password

    password = "é" * 36
    legacy = bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=4)).decode()
    assert verify_password(password + "x", legacy) == (False, None)


@pytest.mark.parametrize("stored", ["", "plaintext", "$2b$invalid", "$argon2id$bad"])
def test_malformed_hash_fails_safely(stored):
    from app.api.auth.passwords import verify_password

    assert verify_password("plaintext", stored) == (False, None)


def test_missing_account_still_performs_password_verification():
    from argon2 import PasswordHasher

    from app.api.auth.passwords import verify_password

    with patch.object(
        PasswordHasher, "verify", autospec=True, side_effect=PasswordHasher.verify
    ) as verify:
        assert verify_password("unregistered", None) == (False, None)
    verify.assert_called_once()
    assert verify.call_args.args[1].startswith("$argon2id$")
