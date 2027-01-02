import sqlite3

from fastapi import HTTPException
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import models, schemas
from .passwords import hash_password, verify_password


def create_user(db: Session, user: schemas.UserCreate) -> models.User:
    """Store canonical email addresses so the unique index also covers races."""
    conflict = HTTPException(status_code=409, detail="Email or username already taken")
    existing = select(models.User.id).where(
        or_(
            func.lower(models.User.email) == user.email,
            models.User.username == user.username,
        )
    )
    if db.scalar(existing) is not None:
        raise conflict

    account = models.User(
        email=user.email,
        username=user.username,
        hashed_password=hash_password(user.password),
    )
    db.add(account)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if getattr(exc.orig, "pgcode", None) == "23505" or (
            isinstance(exc.orig, sqlite3.IntegrityError)
            and "UNIQUE constraint failed" in str(exc.orig)
        ):
            raise conflict from exc
        raise
    db.refresh(account)
    return account


def authenticate_user(db: Session, email: str, password: str) -> models.User | None:
    """Authenticate a normalized address, rejecting ambiguous legacy matches."""
    query = select(models.User).where(func.lower(models.User.email) == email).limit(2)
    matches = db.scalars(query).all()
    user = matches[0] if len(matches) == 1 else None
    valid, upgraded = verify_password(password, user.hashed_password if user else None)
    if not valid or not user or not user.is_active:
        return None
    if upgraded:
        user.hashed_password = upgraded
        db.commit()
    return user
