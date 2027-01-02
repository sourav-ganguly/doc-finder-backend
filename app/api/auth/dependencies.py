from fastapi import Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.database import get_db

from . import models
from .tokens import token_user_id

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")


def get_active_user(
    token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)
) -> models.User:
    user_id = token_user_id(token)
    user = db.get(models.User, user_id) if user_id is not None else None
    if not user or not user.is_active:
        raise HTTPException(
            status_code=401,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user
