# Email authentication

## Contract and boundaries

The FastAPI auth router handles HTTP, SlowAPI limits attempts per client, Pydantic
validates credentials, and the service owns SQLAlchemy transactions. Dedicated
modules handle password hashing and signed access tokens. Only the public
user schema and token schema cross the response boundary.

| Request | Successful response | Failures |
| --- | --- | --- |
| POST /auth/register with JSON email, username, password | 201 with id, email, username, is_active, created_at, updated_at | 422 invalid input, 409 duplicate email or username |
| POST /auth/login with JSON email and password, or OAuth2 form username (email) and password | 200 with access_token and token_type bearer | 422 invalid input, 401 incorrect credentials or inactive account |
| GET /auth/me with Authorization header containing Bearer and the token | 200 with the public user | 401 missing, invalid or expired token, deleted or inactive user |

Both credential endpoints enforce AUTH_RATE_LIMIT (default 10/minute per IP,
per endpoint, per worker) and return 429 when exceeded. The existing in-memory
limiter does not share counters across workers. Login returns 415 for unsupported
content types and 400 for malformed multipart data.
Validation errors must never echo request bodies or passwords. Authentication
failures use a generic 401 and a Bearer challenge. Registration discloses a
conflict so that clients can ask users to sign in or choose another username.

## Identity and storage

1. Trim outer whitespace and validate a single email address with email-validator.
   Reject display names. Use the normalized address in lowercase for storage and
   lookup. Preserve plus tags and dots. This is a case-insensitive account policy.
   Syntax checks do not prove mailbox ownership or deliverability.
2. Trim usernames and retain case-sensitive uniqueness. Require 1–64 characters.
   Accept 15–128 character passwords on registration, including Unicode and spaces.
   Reject all-whitespace passwords. Preserve the exact password during verification
   and allow shorter legacy passwords at login.
3. Check for existing users, including mixed-case legacy addresses. Never select
   arbitrarily among multiple legacy matches. An operator must resolve such
   collisions before those accounts can log in. All new writes use the canonical
   address, so the existing unique email and username indexes arbitrate concurrent
   registrations. On a uniqueness race roll back and return 409. No new columns
   are needed. All writers must follow the same normalization policy.
4. Store salted Argon2id hashes. Continue verifying existing bcrypt hashes and
   upgrade them after successful login. Run a dummy password check for missing
   accounts. Legacy bcrypt passwords over 72 UTF-8 bytes require a reset because
   verifying only a prefix could accept a different password. Run database and
   password work in synchronous FastAPI handlers to keep the event loop available.

## Token lifecycle and rollout

Issue HS256 access tokens with the immutable user ID as a string subject and a
required expiration (default 30 minutes). Use a deployment-specific SECRET_KEY
of at least 32 bytes. Reject missing or invalid configuration with 503 on token
operations. Never fall back to a shared key. Pin the algorithm server-side.
Validate the signature, expiration and subject before loading the current user
from the database. Check active status on each protected request. Existing
email-subject tokens require a fresh login after deployment. Rotating the key
invalidates all tokens. Clients should use HTTPS and sign in again on expiry.
Doctor routes and administrative authorization remain unchanged.

Before deployment, check for conflicting legacy accounts in PostgreSQL. Resolve
matches with the account owners before enabling sign-in. Do not merge accounts
automatically.

```sql
SELECT lower(email), array_agg(id)
FROM users
GROUP BY lower(email)
HAVING count(*) > 1;
```

## Verification plan

1. Exercise request models, canonical identities, public response fields, and
   expected status codes against the previous implementation to establish failures.
2. Test registration through login and profile retrieval with isolated database
   sessions, real hashes and signatures, both content types, and legacy rows.
3. Test conflicts, rollback, invalid credentials, token expiry, account changes,
   configuration errors, secret redaction, and rate limiting.
4. Run the entire regression suite and Ruff. Verify the HTTP flow and concurrent
   registrations against a disposable PostgreSQL database before release.
