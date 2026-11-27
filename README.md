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

`compose.yaml` runs three services: `api` (built from the `Dockerfile`, running as a non-root user), `db` (PostgreSQL 16, data in the `postgres_data` volume) and `caddy` (HTTPS for `api.fitch.live`, see `Caddyfile`). PostgreSQL is not published on any host port, and the API is bound to `127.0.0.1:8000`; Caddy exposes it publicly over HTTPS.

Uploaded clothing images are stored in the `image_data` volume, mounted at `/data/images` in the `api` container (see [Wardrobe images](#wardrobe-images)). Compose sets `IMAGE_STORAGE_REQUIRE_MOUNT=true`, so the API refuses to start if that volume is not mounted, rather than silently writing images into the container filesystem where a rebuild would delete them.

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
docker run --rm -v fitch_image_data:/data:ro -v "$PWD":/backup alpine tar czf /backup/images_$(date +%Y%m%d_%H%M).tar.gz -C /data .
docker compose run --rm api alembic upgrade head
docker compose run --rm api alembic current         # should end with "(head)"
docker compose up -d
```

The image volume is named `<project>_image_data`; the project name defaults to the directory name (`fitch` above). Check it with `docker volume ls`.

> **Revision `20261124_0003` permanently deletes data.** It drops the old free-text `clothing_items.image_uri` column, whose values were client-supplied strings (Android device-local paths), not server images. The migration logs how many values it discards. **A downgrade cannot restore them**; only the database backup taken above can. See [Migration `20261124_0003` and data loss](#migration-20261124_0003-and-data-loss).

If the upgrade fails, don't run `docker compose up -d`; the previous API container keeps running on the old code. Restore with `docker compose exec -T db pg_restore --clean --if-exists -U fitch -d fitch < backup_file.dump` if needed. Never remove the `postgres_data` or `image_data` volumes (`docker compose down -v`) to work around a problem.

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
- The owner is always the authenticated user. A `user_id` sent in `POST /items` or `PUT /items/{id}` is ignored, so an item can't be created for, or moved to, another user.

## Wardrobe items

All item endpoints require `Authorization: Bearer <token>`.

| Method & path | Success | Errors |
| --- | --- | --- |
| `POST /items` | `201` with the created item | `401`; `422` invalid body |
| `GET /items` | `200` list of the caller's items. Optional `?status=CLEAN` or `?status=DIRTY`. Stored statuses are matched ignoring case and surrounding spaces, so older rows such as `clean` are included, exactly as in outfit generation | `401`; `422` any other `status` value (the parameter itself is case-sensitive) |
| `GET /items/{id}` | `200` with the item | `401`; `404` not found or another user's item |
| `PUT /items/{id}` | `200` with the updated item | `401`; `404`; `422` invalid body (nothing is changed) |
| `DELETE /items/{id}` | `204`, empty body. Also deletes the item's image file, removes the item from saved outfits and deletes outfits left empty (see [Saved outfits and item deletion](#saved-outfits-and-item-deletion)) | `401`; `404` |
| `POST /items/{id}/clean`, `POST /items/{id}/dirty` | `200` with the item | `401`; `404` |
| `POST /items/laundry/reset` | `200 {"message": "All items set to CLEAN"}` | `401` |

`POST /items` and `PUT /items/{id}` take the same body:

| Field | Required | Rules |
| --- | --- | --- |
| `name` | Yes | Text, 1–100 characters after removing surrounding spaces. Whitespace-only is rejected. |
| `category` | Yes | `TOP`, `BOTTOM`, `SHOES` or `OUTERWEAR`. Any case is accepted and stored upper-case. Outfit generation uses only `TOP`, `BOTTOM` and `SHOES` (see [Outfit generation](#outfit-generation)). |
| `primary_color` | Yes | Free text, 1–32 characters after removing surrounding spaces, stored as sent. Outfit scoring understands hex values and a list of color names (the app sends names such as `Blue`); see [Colors](#colors). Other text is accepted but scores as neutral gray. |
| `pattern` | No (default `SOLID`) | `SOLID`, `STRIPES`, `PLAID`, `GEOMETRIC`, `FLORAL`, `GRAPHIC`, `DOTTED`, `SUBTLE` or `HERRINGBONE`. Any case, stored upper-case. |
| `formality`, `warmth` | No (default `5`) | JSON integer from 1 to 10. `5.0`, `"5"` and `true` are rejected. |
| `waterproof` | No (default `false`) | JSON `true` or `false`. `"true"`, `1` and `0` are rejected. |
| `notes` | No | Text up to 500 characters. Blank becomes `null`. |

Other fields are ignored, including `id`, `status`, `created_at`, `user_id` and `image_uri` (the Android app sends some of them). `status` only changes through the clean/dirty/reset routes. `PUT` replaces the item's fields with the body; a `null` or omitted `notes` keeps the existing notes.

Invalid input returns FastAPI's standard `422` response, with one entry per invalid field:

```json
{"detail": [{"type": "less_than_equal", "loc": ["body", "formality"], "msg": "Input should be less than or equal to 10", "input": 11, "ctx": {"le": 10}}]}
```

These rules apply to requests only. Items stored before they existed (for example with a lowercase category) are still returned unchanged, and can be fixed with a valid `PUT`.

## Wardrobe images

Clothing photos are uploaded to the API and stored on the server. They are private: every image request needs the owner's JWT.

### Endpoints

All three require `Authorization: Bearer <token>` and only work on the caller's own items. Another user's item returns `404`, like the other item routes.

| Method & path | Request | Success | Errors |
| --- | --- | --- | --- |
| `POST /items/{id}/image` | `multipart/form-data`, form field `file` (JPEG, PNG or WebP) | `200 {"item_id": 42, "image_uri": "/items/42/image?v=3f2a9c1b"}` | `401`; `404` item not found; `409` changed by a concurrent request (retry); `413` too large; `415` not a valid JPEG, PNG or WebP; `422` no `file` field |
| `GET /items/{id}/image` | (none) | `200` image bytes with `Content-Type` `image/jpeg`, `image/png` or `image/webp`; `304` if `If-None-Match` matches the `ETag` | `401`; `404` item, image or file not found |
| `DELETE /items/{id}/image` | (none) | `204`; the item is kept and its `image_uri` becomes `null` | `401`; `404` item not found or has no image |

`POST` replaces any existing image. `DELETE /items/{id}` also deletes the item's image file. Every item response (`GET /items`, `GET /items/{id}`, `POST /items`, `PUT /items/{id}`, `GET /outfits/{id}`) includes `image_uri`, or `null` when the item has no image.

### Requirements for the Android app

- **`image_uri` is a relative URL.** Resolve it against the API base URL, `https://api.fitch.live`: `/items/42/image?v=3f2a9c1b` becomes `https://api.fitch.live/items/42/image?v=3f2a9c1b`.
- **Image requests must include the user's JWT** (`Authorization: Bearer <token>`), like any other API call. Load images with an authenticated HTTP client, for example Glide with an OkHttp client that adds the header. The value is not a device file path, so `BitmapFactory.decodeFile` won't work.
- The `v` parameter changes whenever the image is replaced, so cached images never go stale. Treat `image_uri` as opaque and use it exactly as returned.
- `image_uri` is set only by the server; a value sent in `POST /items` or `PUT /items/{id}` is ignored. To add a photo to a new item, call `POST /items`, then `POST /items/{id}/image` with the returned `id`. If the upload fails, retry only the upload. Editing an item without choosing a new photo needs no image request.

### How images are stored

- **Validation:** the file is decoded with Pillow, and only real JPEG, PNG and WebP images are accepted. The format comes from the content, not the filename or `Content-Type`. Images over 50 megapixels are rejected before decoding.
- **Size limit:** uploads larger than `MAX_IMAGE_UPLOAD_BYTES` (default 5 MiB) are rejected with `413` while the request is being received, without trusting `Content-Length`.
- **Normalization:** the EXIF orientation is applied to the pixels, then the image is re-encoded **without metadata**: EXIF (including GPS location), XMP and text chunks are removed; the colour profile is kept. Images larger than 2048 px on the long side are downscaled.
- **Filenames:** the server names every file `<random UUID>.<jpg|png|webp>`. The uploaded filename is never used or stored. Only names in exactly that format are ever read or deleted, which rules out path traversal.
- **Database:** `clothing_items.image_key` stores only that filename. Image bytes are never stored in PostgreSQL. `image_uri` is computed from the key for each response.
- **Location:** files are written to `IMAGE_STORAGE_DIR` (in Docker, the `image_data` volume at `/data/images`). There is no static file route; images are only served through the authenticated endpoint.
- **Consistency:** a new file is decoded, normalized and fully written (temporary file in the same directory, `fsync`, atomic rename) before any database transaction starts. The transaction then only locks the item row (`SELECT ... FOR UPDATE`), swaps the key and commits. The previous file is deleted only after that commit succeeds, and a new file whose commit fails is deleted immediately. Concurrent uploads to the same item are serialized by the row lock, plus a compare-and-swap that keeps this correct on SQLite: the last commit wins, each replaced file is deleted exactly once, and the referenced file is never deleted.

### Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `IMAGE_STORAGE_DIR` | `./data/images` in the repository (`/data/images` in Docker) | Where image files are stored. Created at startup if missing. |
| `MAX_IMAGE_UPLOAD_BYTES` | `5242880` (5 MiB) | Maximum upload size, from 1 byte to 50 MiB. |
| `IMAGE_STORAGE_REQUIRE_MOUNT` | `false` (`true` in Compose) | Refuse to start unless `IMAGE_STORAGE_DIR` is a mounted volume. |

The API refuses to start (`ImageConfigError`) if these are invalid or the directory isn't writable. Caddy has no request body limit by default, so it passes uploads up to the API's limit unchanged. If you add a `request_body` `max_size` to the `Caddyfile`, keep it above `MAX_IMAGE_UPLOAD_BYTES`.

### Migration `20261124_0003` and data loss

This migration replaces the free-text `image_uri` column with `image_key`.

- **Upgrading permanently deletes every existing `image_uri` value.** Those values were strings sent by clients (in practice Android device-local paths such as `/storage/emulated/0/...`), which never referred to a file on the server, so no server image is lost. The migration logs how many values it discards. Take a database backup before upgrading; it's the only copy of those values.
- **The downgrade cannot restore the original values.** It re-creates `image_uri` and fills it only for items with a server-stored image (`/items/{id}/image?key=<image_key>`); every other row gets `NULL`. Upgrading again reads the key back from that value, so server-stored images survive a downgrade followed by an upgrade. Migrations never touch image files.

### Cleanup command

Normal operation leaves no orphaned files. If the process stops between a database commit and a file delete (a crash or a disk error), files can be left behind. The cleanup command finds and fixes them:

```bash
docker compose run --rm api python -m backend.image_cleanup                    # dry run: report only
docker compose run --rm api python -m backend.image_cleanup --delete           # remove orphaned and stale temp files
docker compose run --rm api python -m backend.image_cleanup --clear-missing    # clear references to missing files
```

Locally: `python -m backend.image_cleanup [--delete] [--clear-missing] [--min-age-minutes 60]`.

It reports:
- **Orphaned files:** correctly named image files that no item references.
- **Stale temporary files:** `.upload-*.tmp` files left by an interrupted upload.
- **Missing files:** items whose image file doesn't exist. `GET` returns `404` for them; `--clear-missing` sets their `image_uri` back to `null`.
- **Unrecognized entries:** anything else in the directory. These are only reported, never deleted.

It's a dry run unless `--delete` or `--clear-missing` is given. Files modified within `--min-age-minutes` (default 60) are skipped, so an upload in progress is never removed, and each file is re-checked against the database just before it's deleted. Symlinks are never followed.

Exit codes: `0` nothing left to fix, `1` problems found (or not all fixed), `2` error. That makes it usable from cron, for example weekly:

```cron
0 4 * * 0  cd /path/to/Fitch && docker compose run --rm api python -m backend.image_cleanup --delete >> /var/log/fitch-image-cleanup.log 2>&1
```

### Backup and restore

Back up the database and the image volume **together**: the database holds the keys, the volume holds the files. Restoring only one of them leaves broken images (missing files) or orphaned files.

```bash
# Backup (also part of "Deploying an update" above)
docker compose exec -T db pg_dump -U fitch -d fitch --format=custom > backup_YYYYMMDD_HHMM.dump
docker run --rm -v fitch_image_data:/data:ro -v "$PWD":/backup alpine tar czf /backup/images_YYYYMMDD_HHMM.tar.gz -C /data .

# Restore both from the same point in time
docker compose stop api
docker compose exec -T db pg_restore --clean --if-exists -U fitch -d fitch < backup_YYYYMMDD_HHMM.dump
docker run --rm -v fitch_image_data:/data -v "$PWD":/backup alpine sh -c "find /data -mindepth 1 -delete && tar xzf /backup/images_YYYYMMDD_HHMM.tar.gz -C /data && chown -R 10001 /data"
docker compose start api
docker compose run --rm api python -m backend.image_cleanup     # should report nothing to fix
```

Store backups off the Droplet, for example by downloading them or enabling DigitalOcean Droplet backups.

## Outfit APIs

- Generate recommendations: `GET /items/outfits` (see [Outfit generation](#outfit-generation))
- Save outfit: `POST /outfits`
- List saved outfits: `GET /outfits`
- Outfit details: `GET /outfits/{id}`
- Rename outfit: `PATCH /outfits/{id}`
- Delete outfit: `DELETE /outfits/{id}`

### Outfit generation

`GET /items/outfits` recommends up to 10 outfits from the caller's own wardrobe. It requires `Authorization: Bearer <token>` (`401` without it) and takes no parameters.

**How outfits are built**

- Every outfit is exactly one `TOP`, one `BOTTOM` and one `SHOES` item. `OUTERWEAR` items are valid wardrobe items but are never used in generation.
- Only the caller's items with status `CLEAN` are used. Dirty items come back after `POST /items/{id}/clean` or `POST /items/laundry/reset`. New items are `CLEAN`, so they're used straight away.
- Category and status are compared ignoring case and surrounding spaces, so items saved before validation existed (e.g. category `shoes`) are included.
- Every combination is scored by the existing engine (`backend/scoring.py`): color harmony, pattern harmony, formality alignment and recency.
  - **Recency currently has no effect.** Nothing sets `last_worn_at`, so every outfit gets the same recency points.
  - `warmth` and `waterproof` aren't scored.
  - An older item with no stored `formality` (`NULL`) is scored as `5`, the default for new items. The stored value isn't changed.

**Response:** `200` with a JSON array, best first:

```json
[
  {
    "score": 60.0,
    "item_ids": [12, 18, 25],
    "items": [
      {"id": 12, "name": "White Tee", "category": "TOP", "primary_color": "White",
       "color_hex": "#FFFFFF", "pattern": "SOLID", "image_uri": "/items/12/image?v=3f2a9c1b"},
      {"id": 18, "name": "Black Jeans", "category": "BOTTOM", "primary_color": "black",
       "color_hex": "#000000", "pattern": "SOLID", "image_uri": null},
      {"id": 25, "name": "Boots", "category": "SHOES", "primary_color": "mauve",
       "color_hex": null, "pattern": "SOLID", "image_uri": null}
    ],
    "top": "White Tee", "bottom": "Black Jeans", "shoes": "Boots",
    "top_id": 12, "bottom_id": 18, "shoes_id": 25
  }
]
```

| Field | Meaning |
| --- | --- |
| `score` | Raw total from the scoring engine. Higher is better. It's a **ranking value**, not a percentage or a rating out of 10, and can be negative. Compare it only with other scores. |
| `item_ids` | The three item ids, always in `TOP`, `BOTTOM`, `SHOES` order. Send them unchanged to `POST /outfits` to save the outfit. |
| `items` | The same three items in the same order. **Use the position, not `category`, to tell top, bottom and shoes apart:** `category`, `primary_color` and `pattern` are returned **as stored**, so items saved before validation may have values like `top` or `Shoes`. `color_hex` is the resolved `#RRGGBB`, or `null` if the color isn't recognized. `image_uri` is the same relative URL as on `GET /items` (see [Wardrobe images](#wardrobe-images)), or `null`. |
| `top`, `bottom`, `shoes`, `top_id`, `bottom_id`, `shoes_id` | Item names and ids, kept from the earlier response format for compatibility. |

- **Images:** `image_uri` values still need the user's bearer token to download. Storage keys and file paths are never returned. Everything comes from one database query, so displaying an outfit needs no extra request per item apart from downloading images.
- **Ordering:** `score` descending, then `top_id`, `bottom_id` and `shoes_id` ascending. The same wardrobe always returns the same list in the same order.
- **Limit:** at most 10 outfits. Fewer if there are fewer combinations.
- **Empty result:** `200 []` when the caller has no clean `TOP`, `BOTTOM` or `SHOES` item, including an empty wardrobe. It's never an error. The client can tell which category is missing from its own `GET /items` data.

**Using it from the app**

- Show the outfits in the returned order.
- "Regenerate" should move to the next outfit in the list, not request a new list. The same wardrobe gives the same list.
- Request a new list after the wardrobe changes: items added, edited or deleted, marked clean or dirty, or a laundry reset.
- Save the outfit on screen with `POST /outfits` and its `item_ids`.

#### Colors

`primary_color` is stored exactly as sent. For scoring and for `color_hex`, it's resolved like this:

- **Hex:** `#RGB` or `#RRGGBB`, any case. Returned as upper-case `#RRGGBB` (`#abc` becomes `#AABBCC`). Six hex digits without `#` (`2F6FED`) are also accepted, as before.
- **Names**, in any case, with surrounding or repeated spaces ignored and `-` or `_` treated as a space. "grey" is read as "gray" anywhere, so "Light-Grey" means light gray.

| Group | Names (hex) |
| --- | --- |
| Neutrals | black `#000000`, white `#FFFFFF`, off white `#FAF9F6`, ivory `#FFFFF0`, cream `#FFFDD0`, beige `#F5F5DC`, tan `#D2B48C`, camel `#C19A6B`, khaki `#C3B091`, brown `#8B4513`, dark brown `#5C4033`, gray `#808080`, light gray `#D3D3D3`, dark gray `#404040`, charcoal `#36454F`, silver `#C0C0C0` |
| Blues | navy `#000080`, blue `#0000FF`, light blue `#ADD8E6`, sky blue `#87CEEB`, royal blue `#4169E1`, denim `#1560BD`, teal `#008080`, turquoise `#40E0D0` |
| Greens | green `#008000`, dark green `#006400`, olive `#808000`, mint `#98FF98`, lime `#32CD32` |
| Yellows and oranges | yellow `#FFFF00`, mustard `#FFDB58`, gold `#FFD700`, orange `#FFA500`, rust `#B7410E`, coral `#FF7F50` |
| Reds and pinks | red `#FF0000`, burgundy `#800020`, maroon `#800000`, pink `#FFC0CB`, hot pink `#FF69B4` |
| Purples | purple `#800080`, lavender `#E6E6FA` |
| Aliases | offwhite → off white, navy blue → navy, baby blue → light blue, wine → burgundy, fuchsia → hot pink |

Anything else, such as an unlisted name like "mauve", a typo, or malformed hex like `#12345`, isn't guessed. It scores as neutral gray (the engine's existing fallback) and has `color_hex: null`. Stored values are never rewritten. The list is in `backend/colors.py`.

#### Performance

Every `TOP` × `BOTTOM` × `SHOES` combination is scored, so the time grows with the product of the three counts. Each item's scoring inputs are read once, color conversions are cached, and only the best 10 are kept (`heapq.nlargest` over a generator) instead of sorting every combination.

Scoring time measured on a development machine (median, same synthetic wardrobes):

| Clean tops × bottoms × shoes | Combinations | Before #11 | Now |
| --- | --- | --- | --- |
| 10 × 10 × 5 | 500 | 4 ms | 3 ms |
| 30 × 30 × 15 | 13,500 | 125 ms | 72 ms |
| 60 × 60 × 30 | 108,000 | 1.03 s | 0.59 s |
| 100 × 100 × 50 | 500,000 | 5.0 s | 2.8 s |

Typical wardrobes take milliseconds. Very large ones are still slow, and the API runs one worker (see the `Dockerfile`), so a multi-second generation delays other requests. If that becomes a problem, the next step is limiting the candidates per category before combining them. That would change which outfits are considered, so it needs its own decision.

### Saved outfits and item deletion

A saved outfit can only contain the owner's own items. Deleting a wardrobe item (`DELETE /items/{id}`) updates the saved outfits that contain it:

- The item is removed from every saved outfit that contains it.
- The other items in those outfits are kept, in their original order.
- **A saved outfit left with no items is deleted automatically.** Afterwards it's missing from `GET /outfits`, and `GET`, `PATCH` and `DELETE /outfits/{id}` return `404`. The response to the item deletion is still `204` with an empty body and doesn't list the removed outfits, so clients should reload their outfit list.
- Outfits that don't contain the item, other wardrobe items and other users' data are not changed.

All of this happens in one database transaction together with the item deletion. If any step fails, nothing is changed, and the item's image file is only deleted after the transaction commits.

On PostgreSQL, the deletion locks the item and then the affected outfits (in ascending id order) before removing any links. `DELETE /outfits/{id}` and `PATCH /outfits/{id}` lock their outfit before changing it. `PATCH` and `POST /outfits` build their response before committing, so a deletion that runs right after their commit can't turn a successful request into an error.

These overlapping requests are protected, and each is covered by a PostgreSQL test in `tests/test_outfit_integrity.py`:

| Overlapping requests | Result |
| --- | --- |
| Two item deletions that empty the same outfit | Run one after the other; the outfit is deleted, not left empty |
| `DELETE /outfits/{id}` after an item deletion removed that outfit | Waits for it, then `404` |
| Item deletion while `DELETE /outfits/{id}` holds the outfit | Waits for it; both succeed (`204`), no deadlock |
| `PATCH /outfits/{id}` after an item deletion removed that outfit | Waits for it, then `404` |
| Item deletion while `PATCH /outfits/{id}` holds the outfit | `PATCH` returns `200` with the outfit as it committed it; the deletion then removes the item and, if it's empty, the outfit |
| `POST /outfits` commits, then an item deletion empties the new outfit | `POST` returns `201` with the outfit as it committed it; the deletion removes the new outfit |
| Item deletion commits, then `POST /outfits` with that item | **Known limitation (#15):** `500` (foreign-key error) instead of `404`. Nothing is saved |

Other combinations aren't specifically covered. Known gaps tracked in #15:
- The `POST /outfits` case in the last table row.
- `GET /outfits` and `GET /outfits/{id}` read with several queries, so a read that overlaps an item deletion can see a mix of before and after (for example, `item_ids` and `items` that don't match).

Outfits that became empty before this behavior existed are not removed automatically. To check a database for them (read-only):

```sql
SELECT o.id, o.user_id, o.outfit_name, o.created_at
FROM outfits o
WHERE NOT EXISTS (SELECT 1 FROM outfit_items oi WHERE oi.outfit_id = o.id);
```

Inspecting production and any cleanup is part of #14.

## Tests

Run regression tests:

```bash
python -m pytest -q tests/test_api.py
```

Install the test dependencies first: `pip install -r requirements-dev.txt` (it includes `requirements.txt`).

Run authentication security tests (JWT configuration, startup checks, token verification, auth on every protected route):

```bash
python -m pytest -q tests/test_auth_security.py
```

The tests generate a random JWT secret for each run, so no signing key is committed. They don't need a `.env` file.

Run saved-outfit integrity tests (item deletion policy, rollback, and PostgreSQL concurrency tests that run only with `TEST_POSTGRES_URL`, see below):

```bash
python -m pytest -q tests/test_outfit_integrity.py
```

Run wardrobe item tests (single-item retrieval, input validation, status filter, ownership, update and delete):

```bash
python -m pytest -q tests/test_items.py
```

Run image upload, storage and cleanup tests:

```bash
python -m pytest -q tests/test_images.py tests/test_image_cleanup.py
```

They use a temporary image directory per test, so nothing is written to `data/images`. Run everything with `python -m pytest -q`.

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

## Android Backend Connectivity (FE-01)

The Android application dynamically configures the backend base URL via Gradle `buildConfigField` in `app/build.gradle.kts`, removing any hardcoded URLs from `ApiClient.java`.

### Configurations:
1. **Live DigitalOcean Backend (Default)**:
   - Configured automatically to use `https://api.fitch.live/` (hosted on DigitalOcean `107.170.68.36`).
   - The app connects to the live API out-of-the-box on both emulators and physical devices without running any local terminal scripts.
2. **Local FastAPI Backend (Android Emulator)**:
   - If running a local backend on your computer via `uvicorn backend.main:app --reload`, override `baseUrl` when building:
     ```powershell
     ./gradlew assembleDebug -PbaseUrl=http://10.0.2.2:8000/
     ```
3. **Alternative Local Testing (`adb reverse`)**:
   - If you prefer using `http://127.0.0.1:8000/` on host machine, run:
     ```powershell
     adb -e reverse tcp:8000 tcp:8000
     ./gradlew assembleDebug -PbaseUrl=http://127.0.0.1:8000/
     ```
4. **Physical Android Device (Local Wi-Fi)**:
   - Start Uvicorn bound to `0.0.0.0` and build with your computer's local IP (e.g. `192.168.1.X`):
     ```powershell
     uvicorn backend.main:app --host 0.0.0.0 --port 8000
     ./gradlew assembleDebug -PbaseUrl=http://192.168.1.X:8000/
     ```
5. **Cleartext Traffic Security**:
   - Cleartext HTTP (`http://`) is strictly prohibited in release builds (`android:usesCleartextTraffic="true"` is scoped exclusively to `src/debug/AndroidManifest.xml`).
   - Existing JWT authentication interceptors (`Authorization: Bearer <token>`) are preserved across all configurations.

## Camera Integration & Virtual World

The application supports both camera integration methods covered in the course slides (`22_CameraAndSensors.pptx`):

1. **In-App CameraX Capture (`CameraXDialog`)**:
   - Built using Jetpack CameraX (`androidx.camera:camera-core`, `camera-camera2`, `camera-lifecycle`, `camera-view`).
   - Features in-app live camera preview (`PreviewView`), front/rear camera lens switching (`ProcessCameraProvider`, `CameraSelector`), and picture capture (`ImageCapture`).
2. **System Camera App Intent (`MediaStore.ACTION_IMAGE_CAPTURE`)**:
   - Launches the system camera application via implicit intent and receives captured photo file URIs via `FileProvider`.

### Emulator Virtual Scene (3D Virtual World)
To display the 3D Virtual World (Virtual Scene) instead of the default emulated green mascot figure in the Android Emulator:
- In `~/.android/avd/<AVD_NAME>.avd/config.ini`, both front and rear camera options have been set to `virtualscene`:
  ```ini
  hw.camera.back=virtualscene
  hw.camera.front=virtualscene
  ```
- In the Android Emulator camera view, hold **Alt** (or **Shift**) and use **WASD** keys to move around the 3D Virtual Scene world.


