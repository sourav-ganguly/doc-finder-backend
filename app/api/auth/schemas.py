from datetime import datetime
from typing import Annotated, Literal

from email_validator import validate_email
from pydantic import AfterValidator, BaseModel, ConfigDict, Field, StringConstraints


def normalize_email(value: str) -> str:
    """Validate a bare address without parsing display names or querying DNS."""
    address = validate_email(value.strip(), check_deliverability=False)
    return address.normalized.lower()


NormalizedEmail = Annotated[
    str, AfterValidator(normalize_email), Field(json_schema_extra={"format": "email"})
]


class UserBase(BaseModel):
    email: NormalizedEmail
    username: str


class UserCreate(UserBase):
    username: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True, min_length=1, max_length=64, pattern=r"^[^\x00]+$"
        ),
    ]
    password: str = Field(
        min_length=15,
        max_length=128,
        pattern=r"\S",
        repr=False,
        json_schema_extra={"format": "password"},
    )


class UserLogin(BaseModel):
    email: NormalizedEmail
    password: str = Field(
        min_length=1,
        max_length=1024,
        repr=False,
        json_schema_extra={"format": "password"},
    )


class LoginForm(UserLogin):
    email: NormalizedEmail = Field(alias="username")
    grant_type: Literal["password"] = "password"


class User(UserBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    is_active: bool
    created_at: datetime
    updated_at: datetime


class Token(BaseModel):
    access_token: str
    token_type: str
