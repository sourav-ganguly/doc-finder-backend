from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import bcrypt
import jwt
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.api.auth import schemas, service
from app.api.auth.models import User
from app.database import Base, get_db

with patch.object(Base.metadata, "create_all"):
    from app.main import app

KEY = "test-only-signing-key-with-at-least-48-bytes-of-data"
EMAIL = "ada+work@example.com"
PASSWORD = " a long 🔑 passphrase "
ACCOUNT = {"email": EMAIL, "username": "Ada", "password": PASSWORD}
LOGIN = {"email": EMAIL, "password": PASSWORD}


@pytest.fixture
def sessions(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'auth.db'}")
    User.__table__.create(engine)
    yield sessionmaker(bind=engine)
    engine.dispose()


@pytest.fixture
def client(sessions, monkeypatch):
    def isolated_db():
        with sessions() as db:
            yield db

    monkeypatch.setenv("SECRET_KEY", KEY)
    monkeypatch.setenv("ACCESS_TOKEN_EXPIRE_MINUTES", "10")
    monkeypatch.setitem(app.dependency_overrides, get_db, isolated_db)
    app.state.limiter.reset()
    with TestClient(app) as client:
        yield client
    app.state.limiter.reset()


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def assert_unauthorized(response):
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"
    assert PASSWORD not in response.text


@pytest.mark.parametrize("use_form", [False, True])
def test_register_login_and_profile(client, sessions, use_form):
    registered = client.post(
        "/auth/register",
        json={**ACCOUNT, "email": " Ada+Work@EXAMPLE.com ", "username": " Ada "},
    )
    assert registered.status_code == 201
    profile = registered.json()
    assert set(profile) == {
        "id",
        "email",
        "username",
        "is_active",
        "created_at",
        "updated_at",
    }
    assert profile["email"] == EMAIL
    assert profile["username"] == "Ada"
    assert profile["is_active"] is True
    with sessions() as db:
        user = db.get(User, profile["id"])
        assert user.email == EMAIL
        assert user.hashed_password.startswith("$argon2id$")
        assert PASSWORD not in user.hashed_password

    if use_form:
        login = client.post(
            "/auth/login", data={"username": EMAIL.upper(), "password": PASSWORD}
        )
    else:
        login = client.post("/auth/login", json={**LOGIN, "email": EMAIL.upper()})
    assert login.status_code == 200
    assert login.headers["cache-control"] == "no-store"
    assert set(login.json()) == {"access_token", "token_type"}
    assert login.json()["token_type"] == "bearer"
    token = login.json()["access_token"]

    claims = jwt.decode(token, KEY, algorithms=["HS256"])
    assert claims["sub"] == str(profile["id"])
    assert 590 <= claims["exp"] - datetime.now(timezone.utc).timestamp() <= 600
    me = client.get("/auth/me", headers=bearer(token))
    assert me.status_code == 200
    assert me.json() == profile


@pytest.mark.parametrize(
    "path,body",
    [
        ("register", {"json": {**ACCOUNT, "email": "invalid"}}),
        ("register", {"json": {"password": PASSWORD}}),
        ("register", {"json": {**ACCOUNT, "password": "short-secret"}}),
        ("login", {"json": {"password": PASSWORD}}),
        ("login", {"json": {**LOGIN, "email": "invalid"}}),
        ("login", {"data": {"username": "invalid", "password": PASSWORD}}),
        (
            "login",
            {
                "content": '{"password":"passphrase"',
                "headers": {"content-type": "application/json"},
            },
        ),
    ],
)
def test_validation_never_echoes_credentials(client, sessions, path, body):
    response = client.post(f"/auth/{path}", **body)
    assert response.status_code == 422
    assert "passphrase" not in response.text
    assert "short-secret" not in response.text
    with sessions() as db:
        assert db.query(User).count() == 0


def test_registration_conflicts_and_recovery(client, sessions):
    assert client.post("/auth/register", json=ACCOUNT).status_code == 201
    for other in (
        {"email": EMAIL.upper(), "username": "Other"},
        {"email": "b@example.com", "username": " Ada "},
    ):
        response = client.post("/auth/register", json={**ACCOUNT, **other})
        assert response.status_code == 409
    with sessions() as db:
        assert db.query(User).count() == 1
    assert client.post("/auth/login", json=LOGIN).status_code == 200


def test_login_failures_are_indistinguishable_and_revocation_is_immediate(
    client, sessions
):
    assert client.post("/auth/register", json=ACCOUNT).status_code == 201
    unknown = client.post("/auth/login", json={**LOGIN, "email": "missing@example.com"})
    wrong = client.post("/auth/login", json={**LOGIN, "password": PASSWORD.strip()})
    token = client.post("/auth/login", json=LOGIN).json()["access_token"]
    with sessions.begin() as db:
        db.query(User).update({"is_active": False})
    inactive = client.post("/auth/login", json=LOGIN)
    for response in (unknown, wrong, inactive):
        assert_unauthorized(response)
        assert response.json() == unknown.json()
    assert_unauthorized(client.get("/auth/me", headers=bearer(token)))
    with sessions.begin() as db:
        db.query(User).delete()
    assert_unauthorized(client.get("/auth/me", headers=bearer(token)))


def test_legacy_account_upgrade_and_ambiguous_addresses(client, sessions):
    legacy = bcrypt.hashpw(b"short", bcrypt.gensalt(rounds=4)).decode()
    with sessions.begin() as db:
        db.add(User(email=EMAIL.upper(), username="legacy", hashed_password=legacy))
    assert client.post("/auth/register", json=ACCOUNT).status_code == 409
    login = {**LOGIN, "password": "short"}
    assert client.post("/auth/login", json=login).status_code == 200
    with sessions.begin() as db:
        assert db.query(User).one().hashed_password.startswith("$argon2id$")
        db.add(User(email=EMAIL, username="second", hashed_password=legacy))
    assert_unauthorized(client.post("/auth/login", json=login))


def test_profile_requires_valid_signature_subject_and_expiration(client):
    assert client.post("/auth/register", json=ACCOUNT).status_code == 201
    future = datetime.now(timezone.utc) + timedelta(minutes=5)
    valid = {"sub": "1", "exp": future}
    assert_unauthorized(client.get("/auth/me"))
    for token in (
        "junk",
        jwt.encode(valid, KEY + "wrong"),
        jwt.encode(valid, KEY, algorithm="HS384"),
        jwt.encode({"sub": "1"}, KEY),
        jwt.encode({"exp": future}, KEY),
        jwt.encode({**valid, "exp": 1}, KEY),
        jwt.encode({**valid, "sub": EMAIL}, KEY),
        jwt.encode({**valid, "sub": "9" * 100}, KEY),
        jwt.encode({**valid, "sub": "9999"}, KEY),
    ):
        assert_unauthorized(client.get("/auth/me", headers=bearer(token)))


@pytest.mark.parametrize("key", [None, "your-secret-key", " " * 32])
def test_token_operations_fail_closed_without_secret(client, monkeypatch, key):
    assert client.post("/auth/register", json=ACCOUNT).status_code == 201
    token = client.post("/auth/login", json=LOGIN).json()["access_token"]
    if key is None:
        monkeypatch.delenv("SECRET_KEY")
    else:
        monkeypatch.setenv("SECRET_KEY", key)
    assert client.post("/auth/login", json=LOGIN).status_code == 503
    assert client.get("/auth/me", headers=bearer(token)).status_code == 503


def test_registration_is_rate_limited(client):
    with patch(
        "app.api.auth.router.service.create_user", side_effect=HTTPException(409)
    ):
        for _ in range(10):
            assert client.post("/auth/register", json=ACCOUNT).status_code == 409
        assert client.post("/auth/register", json=ACCOUNT).status_code == 429


def test_login_is_rate_limited(client):
    with patch("app.api.auth.router.service.authenticate_user", return_value=None):
        for _ in range(10):
            assert_unauthorized(client.post("/auth/login", json=LOGIN))
        assert client.post("/auth/login", json=LOGIN).status_code == 429


def test_openapi_documents_both_login_formats(client):
    schema = client.get("/openapi.json").json()
    contents = schema["paths"]["/auth/login"]["post"]["requestBody"]["content"]
    assert {"application/json", "application/x-www-form-urlencoded"} <= contents.keys()


def test_conflicting_insert_rolls_back_session(sessions):
    with sessions() as db:
        # Insert a competing row after the availability check, before commit.
        def competing_insert(obj):
            with sessions.begin() as competing:
                competing.add(
                    User(email=obj.email, username="taken", hashed_password="hash")
                )
            original_add(obj)

        original_add = db.add
        with patch.object(db, "add", side_effect=competing_insert):
            with pytest.raises(HTTPException) as error:
                service.create_user(db, schemas.UserCreate(**ACCOUNT))
        assert error.value.status_code == 409
        assert db.query(User).count() == 1


@pytest.mark.parametrize("minutes", ["0", "-1", "invalid"])
def test_invalid_token_lifetime_fails_closed(client, monkeypatch, minutes):
    assert client.post("/auth/register", json=ACCOUNT).status_code == 201
    monkeypatch.setenv("ACCESS_TOKEN_EXPIRE_MINUTES", minutes)
    assert client.post("/auth/login", json=LOGIN).status_code == 503


def test_login_rejects_unsupported_grant_and_content_type(client):
    form = {"username": EMAIL, "password": PASSWORD, "grant_type": "client_credentials"}
    assert client.post("/auth/login", data=form).status_code == 422
    assert client.post("/auth/login", content="unsupported").status_code == 415


def test_malformed_multipart_returns_client_error(client):
    response = client.post(
        "/auth/login",
        content="passphrase",
        headers={"content-type": "multipart/form-data; boundary=example"},
    )
    assert response.status_code == 400
    assert "passphrase" not in response.text
