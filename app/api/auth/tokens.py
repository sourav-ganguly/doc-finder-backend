import os
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import HTTPException


def _signing_key() -> str:
    key = os.getenv("SECRET_KEY", "").strip()
    if len(key.encode()) < 32:
        raise HTTPException(status_code=503, detail="Authentication is not configured")
    return key


def create_access_token(user_id: int) -> str:
    try:
        minutes = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "30"))
        if minutes <= 0:
            raise ValueError
        expires = datetime.now(timezone.utc) + timedelta(minutes=minutes)
    except (ValueError, OverflowError) as exc:
        raise HTTPException(status_code=503, detail="Invalid token lifetime") from exc
    return jwt.encode(
        {"sub": str(user_id), "exp": expires}, _signing_key(), algorithm="HS256"
    )


def token_user_id(token: str) -> int | None:
    try:
        payload = jwt.decode(
            token,
            _signing_key(),
            algorithms=["HS256"],
            options={"require": ["sub", "exp"]},
        )
        subject = payload["sub"]
        if (
            not isinstance(subject, str)
            or not subject.isascii()
            or not subject.isdecimal()
        ):
            return None
        user_id = int(subject)
        # Match the users table's PostgreSQL serial primary key.
        return user_id if 0 < user_id <= 2_147_483_647 else None
    except (jwt.InvalidTokenError, ValueError, TypeError, OverflowError):
        return None
