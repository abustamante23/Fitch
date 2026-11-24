# Fitch (Digital Wardrobe)

Backend for Digital Wardrobe using FastAPI, SQLAlchemy, PostgreSQL/SQLite, JWT auth, and Alembic migrations.

## Setup

1. Install dependencies:

```bash
pip install -r requirements.txt
```

2. Create local env file:

```bash
cp .env.example .env
```

PowerShell:

```powershell
Copy-Item .env.example .env
```

3. Generate a JWT signing secret and configure the env vars in `.env`:

```bash
python -c "import secrets; print(secrets.token_urlsafe(64))"
```

```env
DATABASE_URL=sqlite:///./Fitch.db
JWT_SECRET_KEY=<paste the generated value here>
JWT_ALGORITHM=HS256
ACCESS_TOKEN_EXPIRE_MINUTES=60
```

`.env.example` ships with an empty `JWT_SECRET_KEY` on purpose, so the API won't start until you set your own. See [JWT secret configuration](#jwt-secret-configuration) for the rules.

For PostgreSQL, use a Psycopg SQLAlchemy URL:

```env
DATABASE_URL=postgresql+psycopg://app_user:password@localhost:5432/digital_wardrobe
```

> **Note:** if `DATABASE_URL` is not set (in the environment or `.env`), the app and Alembic silently fall back to `sqlite:///./Fitch.db`. Run `python -m alembic current` and check which database it connects to before running migrations.

## PostgreSQL Initialization

Create a database and an owning role once per environment. Using `psql` as a PostgreSQL superuser:

```sql
CREATE ROLE app_user WITH LOGIN PASSWORD 'choose-a-strong-password';
CREATE DATABASE digital_wardrobe OWNER app_user;
```

For local development, Docker works as well:

```bash
docker run -d --name fitch-postgres \
  -e POSTGRES_USER=app_user -e POSTGRES_PASSWORD=choose-a-strong-password \
  -e POSTGRES_DB=digital_wardrobe \
  -p 127.0.0.1:5432:5432 -v fitch-pgdata:/var/lib/postgresql/data postgres:16
```

Then set `DATABASE_URL` to match, and create the schema with `python -m alembic upgrade head`. Don't create tables manually; Alembic owns the schema.

## Database Migrations (Alembic)

All schema changes are managed through Alembic.

Run all pending migrations:

```bash
python -m alembic upgrade head
```

Check current revision:

```bash
python -m alembic current
python -m alembic history
```

### `users.updated_at` migration note

The `users.updated_at` column is managed by Alembic revision `20261029_0002`.

If your database already has `users.updated_at` from the previously used standalone SQL script, the Alembic migration safely detects the existing column, validates its type, backfills null values, and enforces the expected non-null final state.

### Upgrading an existing database

Use this for any database that already holds data, including a development database still at `20261013_0001`:

1. **Back up first:**
   ```bash
   pg_dump --format=custom --file=backup_$(date +%Y%m%d_%H%M).dump "postgresql://app_user:PASSWORD@HOST:5432/digital_wardrobe"
   ```
2. **Check where it is:** `python -m alembic current` (with `DATABASE_URL` pointing at that database).
3. **Upgrade:** `python -m alembic upgrade head`.
4. **Verify:**
   - `python -m alembic current` should print the latest revision followed by `(head)`.
   - `python -m alembic check` should print `No new upgrade operations detected.`

**Never drop, truncate, or recreate an existing database to work around a migration failure.** Stop, keep the backup, and fix the migration instead. To restore the backup: `pg_restore --clean --if-exists --dbname=... backup_file.dump`.

### Development vs. production procedure

**Development** (changing the schema):
1. Change the SQLAlchemy models in `backend/models.py`.
2. Generate a migration: `python -m alembic revision --autogenerate -m "short description"`.
3. **Review the generated file** in `alembic/versions/`; autogenerate can miss or misdetect changes (e.g. renames, server defaults, data backfills).
4. Apply it locally (`python -m alembic upgrade head`) and run the tests. `tests/test_migrations.py` fails if the models and migrations disagree.
5. Commit the model change and the migration together.

**Production / shared environments** (applying migrations):
1. Back up the database (see above).
2. Deploy the new code, then run `python -m alembic upgrade head` once, before starting the new API version. With Docker, follow [Run with Docker Compose](#run-with-docker-compose).
3. Verify with `python -m alembic current` and `python -m alembic check`, then smoke-test `GET /health` and a login.
4. If the upgrade fails, don't start the new API version; restore from the backup or fix the migration.

## Run API

```bash
uvicorn backend.main:app --reload
```

Useful endpoints:

- `http://127.0.0.1:8000/health`
- `http://127.0.0.1:8000/docs`
- `http://127.0.0.1:8000/redoc`

## Run with Docker Compose

`compose.yaml` runs two services: `api` (built from the `Dockerfile`, running as a non-root user) and `db` (PostgreSQL 16, data in the `postgres_data` volume). PostgreSQL is not published on any host port, and the API is bound to `127.0.0.1:8000`; put an HTTPS reverse proxy in front of it to expose it publicly.

**1. Create a `.env` next to `compose.yaml`** (it's gitignored and excluded from the image by `.dockerignore`):

```env
POSTGRES_PASSWORD=<python3 -c "import secrets; print(secrets.token_urlsafe(32))">
JWT_SECRET_KEY=<python3 -c "import secrets; print(secrets.token_urlsafe(64))">
```

`POSTGRES_PASSWORD` must contain only URL-safe characters (no `@ : / # ?`), because Compose embeds it in `DATABASE_URL`. `token_urlsafe` output is safe. Compose refuses to start if either variable is missing. On a server, `chmod 600 .env`.

**2. First-time setup:**

```bash
docker compose build
docker compose run --rm api alembic upgrade head   # starts db, waits until healthy, creates the schema
docker compose up -d
docker compose ps                                   # both services should become "healthy"
```

**3. Deploying an update.** Migrations are deliberately **not** run when the container starts, so a deploy can never upgrade the database without a backup:

```bash
git pull
docker compose build
docker compose exec -T db pg_dump -U fitch -d fitch --format=custom > backup_$(date +%Y%m%d_%H%M).dump
docker compose run --rm api alembic upgrade head
docker compose run --rm api alembic current         # should end with "(head)"
docker compose up -d
```

If the upgrade fails, don't run `docker compose up -d`; the previous API container keeps running on the old code. Restore with `docker compose exec -T db pg_restore --clean --if-exists -U fitch -d fitch < backup_file.dump` if needed. Never remove the `postgres_data` volume (`docker compose down -v`) to work around a problem.

**Troubleshooting:**
- `docker compose logs api`: a `JWTConfigError` means `JWT_SECRET_KEY` is missing or insecure (see [JWT secret configuration](#jwt-secret-configuration)).
- The `api` health check calls `GET /health` every 30 seconds; `docker compose ps` shows `unhealthy` if it stops responding.
- Errors about missing tables mean the migrations haven't been run.

## Authentication

Passwords are hashed with Argon2id and only stored as `users.password_hash`. The hash is never returned by any endpoint.

Access tokens are HMAC-signed JWTs with the claims `sub` (user id), `token_type` (`access`) and `exp`. All three are required. Tokens that are expired, unsigned (`alg: none`), signed with a different key or algorithm, or that refer to a deleted user are rejected with `401`.

### JWT secret configuration

| Variable | Required | Rules |
| --- | --- | --- |
| `JWT_SECRET_KEY` | Yes | At least 32 bytes for HS256 (48 for HS384, 64 for HS512). No leading or trailing whitespace. Must not be a known placeholder (such as the old `REPLACE_WITH_SECURE_RANDOM_SECRET`) or contain template words like `CHANGE_ME` or `EXAMPLE`. Must not be repetitive. |
| `JWT_ALGORITHM` | No (default `HS256`) | `HS256`, `HS384` or `HS512` only. `none` and asymmetric algorithms are rejected. |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | No (default `60`) | Whole number from 1 to 10080 (7 days). |

These are checked when `backend.auth` is imported, so `uvicorn backend.main:app` **refuses to start** with an insecure configuration. The error is a `JWTConfigError` explaining what's wrong; it never prints the secret.

Guidelines:
- Generate the secret with `python -c "import secrets; print(secrets.token_urlsafe(64))"`. Its output only uses URL-safe characters, so it's safe in `.env` files and Docker Compose.
- Use a different secret in every environment (local, staging, production).
- Never commit a real secret. `.env` is gitignored; only `.env.example` (with an empty value) is tracked.
- **Rotating the secret** (for example if it leaks) invalidates every issued token, so all users have to log in again. There's no refresh token.
- Alembic doesn't import `backend.auth`, so migrations still run without a JWT secret.

### Production / DigitalOcean deployment

- Set `JWT_SECRET_KEY` on the Droplet only: in the server-side `.env` file that Docker Compose reads, or as an environment variable. Don't put it in the `Dockerfile`, `compose.yaml` or the repository, and don't give it a default value (use `${JWT_SECRET_KEY:?Set JWT_SECRET_KEY}` in Compose so a missing value fails immediately).
- Restrict the server-side `.env` file: `chmod 600 .env`, owned by the deploy user.
- **Existing deployments must be updated before upgrading:** if a server still uses the old placeholder value or a secret shorter than 32 bytes, the new version won't start. Generate a new secret, set it, then deploy. Existing tokens become invalid, so users log in again.
- If the API container keeps restarting after a deploy, check `docker compose logs api` for `JWTConfigError`.

### Register

`POST /auth/register`

```json
{
  "email": "example@example.com",
  "display_name": "Example User",
  "password": "ExamplePassword123!"
}
```

### Login

`POST /auth/login`

```json
{
  "email": "example@example.com",
  "password": "ExamplePassword123!"
}
```

Response:

```json
{
  "access_token": "SIGNED_JWT_ACCESS_TOKEN",
  "token_type": "bearer"
}
```

### Current User

`GET /auth/me` with:

```http
Authorization: Bearer <token>
```

### Change Password (Authenticated)

`PATCH /auth/password`

```json
{
  "current_password": "ExamplePassword123!",
  "new_password": "NewExamplePassword123!"
}
```

Responses:

- `204 No Content` success
- `401` invalid current password
- `400` new password equals current password

`users.updated_at` is set on user creation and updates automatically when user rows change.

## Wardrobe Ownership

- Item and outfit endpoints require authentication.
- Ownership is enforced by `current_user.id`.
- Accessing another user's resources returns `404`.
- Legacy `clothing_items.user_id IS NULL` records are preserved and not auto-assigned.

## Outfit APIs

- Generate recommendations: `GET /items/outfits`
- Save outfit: `POST /outfits`
- List saved outfits: `GET /outfits`
- Outfit details: `GET /outfits/{id}`
- Rename outfit: `PATCH /outfits/{id}`
- Delete outfit: `DELETE /outfits/{id}`

Generated outfits include stable `item_ids` for direct save requests.

## Tests

Run regression tests:

```bash
python -m pytest -q tests/test_api.py
```

The tests need `pytest` and `httpx`, which are not in `requirements.txt`: run `pip install pytest httpx` first.

Run authentication security tests (JWT configuration, startup checks, token verification, auth on every protected route):

```bash
python -m pytest -q tests/test_auth_security.py
```

The tests generate a random JWT secret for each run, so no signing key is committed. They don't need a `.env` file.

Run migration and schema verification tests:

```bash
python -m pytest -q tests/test_migrations.py
```

These check three things on a fresh SQLite database:
- `alembic upgrade head` reaches the single head revision.
- The SQLAlchemy models match the migrated schema.
- Upgrading from the initial revision `20261013_0001` preserves existing data.

To also run them against PostgreSQL, point `TEST_POSTGRES_URL` at an **empty** database:

```bash
TEST_POSTGRES_URL=postgresql+psycopg://app_user:password@localhost:5432/fitch_test python -m pytest -q tests/test_migrations.py
```

The PostgreSQL tests refuse to run if that database already contains tables, and they leave it empty afterwards. Never point `TEST_POSTGRES_URL` at a development or production database.
