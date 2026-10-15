# Fitch
An app created to help you make outfits based on what you have readily available in your closet.

## Backend Database Configuration

### 1) Install backend dependencies

From the repository root:

```bash
pip install -r requirements.txt
```

### 2) Create your local environment file

Copy the example file and edit it as needed:

```bash
cp .env.example .env
```

On PowerShell, you can use:

```powershell
Copy-Item .env.example .env
```

The backend loads `.env` from the repository root automatically. If `DATABASE_URL` is already set by your OS or hosting platform, that value takes precedence over `.env`.
Set your local PostgreSQL password manually in `.env` and do not commit secrets.

### 3) Local development database (SQLite)

If `DATABASE_URL` is not set, the backend defaults to SQLite:

```env
DATABASE_URL=sqlite:///./Fitch.db
```

This keeps local development simple and compatible with the existing app behavior.

### 4) PostgreSQL configuration

To use PostgreSQL, set `DATABASE_URL` to a Psycopg 3 SQLAlchemy URL, for example:

```env
DATABASE_URL=postgresql+psycopg://wardrobe_user:REPLACE_WITH_PASSWORD@localhost:5433/fitch
```

Before starting the backend, PostgreSQL must already be running, and both the target database and application user must already exist.

### 5) Run migrations

Before starting the API, apply schema migrations:

```bash
alembic upgrade head
```

### 6) Start the FastAPI backend locally

From the repository root:

```bash
uvicorn backend.main:app --reload
```

### 7) Useful endpoints

- API docs: `http://127.0.0.1:8000/docs`
- Health check: `http://127.0.0.1:8000/health`

## Task 2 Merged Schema (Checkpoint Extension)

The merged schema includes these entities:

### `users`

- `id` (primary key)
- `email` (required, unique)
- `display_name` (required)
- `password_hash` (required)
- `created_at` (required UTC timestamp)

### `clothing_items`

Includes existing Fitch wardrobe fields plus:

- `user_id` (foreign key to `users.id`, currently nullable for safe migration of existing records)
- `image_uri` (currently nullable for safe migration of existing records)
- `notes` (optional text)

### `outfits`

- `id` (primary key)
- `user_id` (required foreign key to `users.id`)
- `outfit_name` (required)
- `created_at` (required UTC timestamp)

### `outfit_items`

Join table for many-to-many item composition in saved outfits:

- Composite primary key: (`outfit_id`, `item_id`) to prevent duplicate outfit/item pairs
- `display_order` (optional integer)
- `outfit_id` cascades on delete to remove only join rows when an outfit is deleted
- Clothing items are not deleted when an outfit is deleted

Passwords are intended to be stored only as secure hashes (Argon2id), never as plaintext. Full authentication behavior (registration endpoint, password hashing and verification, login, JWT, and protected routes) is intentionally deferred to a dedicated authentication task.

### Staged migration strategy for ownership/image requirements

Current migrations preserve existing SQLite data by introducing `clothing_items.user_id` and `clothing_items.image_uri` as nullable columns first.

To enforce required ownership and image references safely:

1. Backfill valid `user_id` values for all existing clothing records after authentication is live.
2. Backfill valid `image_uri` values for existing records as image handling is introduced.
3. Add follow-up migration to enforce `NOT NULL` on `user_id` and `image_uri`.

Do not assign fake/default passwords and do not backfill placeholder hashes.
