from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import ValidationError
from python_multipart.exceptions import FormParserError
from sqlalchemy.orm import Session

from app.config.decorators import auth_rate_limit
from app.database import get_db

from . import models, schemas, service
from .dependencies import get_active_user
from .tokens import create_access_token


class AuthRoute(APIRoute):
    """Keep passwords and entire request bodies out of validation responses."""

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def handle(request: Request):
            try:
                return await handler(request)
            except RequestValidationError as exc:
                errors = [
                    {key: error[key] for key in ("loc", "type", "msg")}
                    for error in exc.errors()
                ]
                raise HTTPException(status_code=422, detail=errors) from exc

        return handle


router = APIRouter(route_class=AuthRoute)


@router.post("/register", response_model=schemas.User, status_code=201)
@auth_rate_limit()
def register_user(
    request: Request, user: schemas.UserCreate, db: Session = Depends(get_db)
):
    """Register an account with an email address, username and password."""
    return service.create_user(db=db, user=user)


async def login_credentials(request: Request) -> schemas.UserLogin:
    media_type = (
        request.headers.get("content-type", "").partition(";")[0].strip().lower()
    )
    try:
        if media_type == "application/json":
            return schemas.UserLogin.model_validate_json(await request.body())
        if media_type in ("application/x-www-form-urlencoded", "multipart/form-data"):
            async with request.form(max_files=0, max_fields=10) as form:
                return schemas.LoginForm.model_validate(form)
    except FormParserError as exc:
        raise HTTPException(status_code=400, detail="Invalid login form") from exc
    except ValidationError as exc:
        raise RequestValidationError(exc.errors()) from exc
    raise HTTPException(status_code=415, detail="Expected JSON or form data")


login_body = {
    "required": True,
    "content": {
        "application/json": {"schema": schemas.UserLogin.model_json_schema()},
        "application/x-www-form-urlencoded": {
            "schema": schemas.LoginForm.model_json_schema(),
        },
    },
}


@router.post(
    "/login", response_model=schemas.Token, openapi_extra={"requestBody": login_body}
)
@auth_rate_limit()
def login_for_access_token(
    request: Request,
    response: Response,
    credentials: schemas.UserLogin = Depends(login_credentials),
    db: Session = Depends(get_db),
):
    """Sign in with JSON or an OAuth2 form using the email as username."""
    user = service.authenticate_user(db, credentials.email, credentials.password)
    if not user:
        raise HTTPException(
            status_code=401,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    return {"access_token": create_access_token(user.id), "token_type": "bearer"}


@router.get("/me", response_model=schemas.User)
def read_profile(user: models.User = Depends(get_active_user)):
    """Return the active account associated with this bearer token."""
    return user
