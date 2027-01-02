# Doc Finder Backend

Backend service for the Doc Finder mobile app, built with FastAPI and PostgreSQL.

## Prerequisites

- Python 3.10+
- `uv` (verify with `uv --version`)
- PostgreSQL running locally (or reachable remotely)

## Setup

1. Create `.env` from the example:

```bash
cp .env.example .env
```

2. Update required environment values in `.env`:

```env
OPENAI_API_KEY=...
ADMIN_PASSWORD=...
DATABASE_URL=postgresql://app_user:password@localhost:5432/doc_finder_db
```

3. Generate a signing key with `openssl rand -hex 32` and set `SECRET_KEY`
   in `.env`. Use a separate key per environment and the same key across its
   workers. Keep the key out of Git. Login and token verification return 503
   when the key is missing or shorter than 32 bytes.

4. Install dependencies:

```bash
uv sync
```

## Run the API

```bash
uv run uvicorn app.main:app --reload
```

Server URL:
- `http://127.0.0.1:8000`

Health check:

```bash
curl http://127.0.0.1:8000/health
```

## Email authentication

Use a test account on a local database. Registration requires a unique username
(1–64 characters), a valid email address, and a password of 15–128 characters.
Addresses are case-insensitive. Registration validates syntax without sending email.

```bash
curl -i http://127.0.0.1:8000/auth/register \
  -H 'Content-Type: application/json' \
  -d '{"email":"ada@example.com","username":"ada","password":"example passphrase only"}'

curl -i http://127.0.0.1:8000/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"email":"ada@example.com","password":"example passphrase only"}'
```

Registration returns a public profile. Login returns `access_token` and
`token_type`. Send the token in the `Authorization` header to retrieve the
current profile. Replace `<access_token>` with the login result.

```bash
curl -i http://127.0.0.1:8000/auth/me -H 'Authorization: Bearer <access_token>'
```

OAuth2 form clients can still send `username` (the email address) and `password`
to the same login URL. Tokens expire after `ACCESS_TOKEN_EXPIRE_MINUTES`
(default 30). See the [authentication design](docs/authentication.md) for
failure responses, legacy account handling, and deployment considerations.

## Run tests

```bash
uv run pytest -v
```

## API docs

- Swagger UI: `http://127.0.0.1:8000/docs`
- ReDoc: `http://127.0.0.1:8000/redoc`