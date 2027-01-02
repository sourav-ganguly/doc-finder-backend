from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.api.auth.schemas import User, UserCreate, UserLogin

EMAIL = "user@example.com"
PASSWORD = "  a longer passphrase 🔑  "


@pytest.mark.parametrize("model", [UserCreate, UserLogin])
def test_credentials_normalize_only_identity_fields(model):
    kwargs = {"username": "  Ada  "} if model is UserCreate else {}
    credentials = model(email=" Ada.L+Work@EXAMPLE.COM ", password=PASSWORD, **kwargs)
    assert credentials.email == "ada.l+work@example.com"
    if model is UserCreate:
        assert credentials.username == "Ada"
    assert credentials.password == PASSWORD
    assert PASSWORD not in repr(credentials)


@pytest.mark.parametrize("model", [UserCreate, UserLogin])
@pytest.mark.parametrize("email", ["Ada <user@example.com>", "a..b@example.com", "x@"])
def test_credentials_require_one_plain_email(model, email):
    kwargs = {"username": "Ada"} if model is UserCreate else {}
    with pytest.raises(ValidationError) as exc:
        model(email=email, password=PASSWORD, **kwargs)
    assert exc.value.errors()[0]["loc"] == ("email",)


def test_normalize_internationalized_domain_for_lookup():
    login = UserLogin(email="User@xn--bcher-kva.example.com", password=PASSWORD)
    assert login.email == "user@bücher.example.com"


@pytest.mark.parametrize("username", [" \t ", "u" * 65, "a\x00b"])
def test_registration_rejects_invalid_username(username):
    with pytest.raises(ValidationError):
        UserCreate(email=EMAIL, username=username, password=PASSWORD)


@pytest.mark.parametrize("password", ["x" * 14, " " * 15, "x" * 129])
def test_registration_rejects_invalid_password(password):
    with pytest.raises(ValidationError):
        UserCreate(email=EMAIL, username="Ada", password=password)


@pytest.mark.parametrize("length", [15, 128])
def test_registration_accepts_password_boundaries_in_characters(length):
    password = "é" * length
    user = UserCreate(email=EMAIL, username="A" * 64, password=password)
    assert user.password == password


def test_login_supports_legacy_passwords_but_bounds_input():
    assert UserLogin(email=EMAIL, password="short").password == "short"
    for password in ("", "x" * 1025):
        with pytest.raises(ValidationError):
            UserLogin(email=EMAIL, password=password)


def test_public_user_can_serialize_legacy_rows_without_exposing_hashes():
    now = datetime.now(timezone.utc)
    row = SimpleNamespace(
        id=1,
        email="User@EXAMPLE.COM",
        username="U" * 65,
        hashed_password="private",
        is_active=True,
        created_at=now,
        updated_at=now,
    )
    assert User.model_validate(row).model_dump() == {
        "id": 1,
        "email": EMAIL,
        "username": row.username,
        "is_active": True,
        "created_at": now,
        "updated_at": now,
    }
