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

3. Configure required env vars in `.env`:

```env
DATABASE_URL=sqlite:///./Fitch.db
JWT_SECRET_KEY=REPLACE_WITH_SECURE_RANDOM_SECRET
JWT_ALGORITHM=HS256
ACCESS_TOKEN_EXPIRE_MINUTES=60
```

For PostgreSQL, use a Psycopg SQLAlchemy URL:

```env
DATABASE_URL=postgresql+psycopg://app_user:password@localhost:5432/digital_wardrobe
```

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

## Run API

```bash
uvicorn backend.main:app --reload
```

Useful endpoints:

- `http://127.0.0.1:8000/health`
- `http://127.0.0.1:8000/docs`
- `http://127.0.0.1:8000/redoc`

## Authentication

Passwords are hashed with Argon2id and only stored as `users.password_hash`.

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
