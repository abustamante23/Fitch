# Fitch (Digital Wardrobe)

Fitch is an Android app for managing a clothing wardrobe and getting outfit suggestions. This repository holds the Android app (`app/`) and its **backend**, a FastAPI service.

This README covers the backend: architecture, setup, configuration, testing, deployment and operations. The endpoint reference is in **[docs/api.md](docs/api.md)**. The current status and audit history are in [docs/backend-status.md](docs/backend-status.md).

## Contents

- [Overview](#overview)
- [Architecture](#architecture)
- [Prerequisites](#prerequisites)
- [Quickstart](#quickstart)
- [Environment variables](#environment-variables)
- [Databases and migrations](#databases-and-migrations)
- [Authentication and JWT configuration](#authentication-and-jwt-configuration)
- [API summary](#api-summary) (stub sections that link to [docs/api.md](docs/api.md))
- [Image storage](#image-storage)
- [Run with Docker Compose](#run-with-docker-compose)
- [Tests](#tests)
- [Continuous integration](#continuous-integration)
- [Android app](#android-app)
- [DigitalOcean deployment](#digitalocean-deployment)
- [Releasing an update](#releasing-an-update)
- [Backup and restore](#backup-and-restore)
- [Troubleshooting](#troubleshooting)
- [Known limitations](#known-limitations)

## Overview

The backend is what the Android app talks to. It provides:

- **Accounts:** registration, login with JWT access tokens, password changes.
- **Wardrobe items:** each user's clothing (category, color, pattern, formality, warmth, waterproof, laundry status), with input validation.
- **Images:** clothing photos uploaded to the server. They're validated, stripped of metadata, stored on a persistent volume, and served only to their owner.
- **Outfit generation:** ranked TOP + BOTTOM + SHOES recommendations from the user's clean items, using a deterministic scoring engine (color harmony, patterns, formality).
- **Saved outfits:** named outfits that stay consistent when wardrobe items are deleted.

Every resource belongs to one user, and other users' data is never visible: it returns `404`.

## Architecture

### Production (from `compose.yaml` and `Caddyfile`)

```text
 Android app
     |  HTTPS  https://api.fitch.live   (TCP 443; HTTP/3 over UDP 443 optional; TCP 80 for certificates and redirect)
     v
+------------------- DigitalOcean Droplet (Docker Compose) --------------------+
|  caddy (caddy:2)              TLS certificates in the caddy_data volume      |
|     | reverse_proxy api:8000  (compose network)                              |
|     v                                                                        |
|  api (built from Dockerfile)  FastAPI + Uvicorn, 1 worker, non-root (uid 10001)
|     |  published only on 127.0.0.1:8000 on the host, never publicly          |
|     |-- SQLAlchemy --> db (postgres:16)   database/user "fitch",             |
|     |                  data in postgres_data, no host port                   |
|     '-- files -------> /data/images      image_data volume                   |
+------------------------------------------------------------------------------+
```

- **Caddy** terminates HTTPS for `api.fitch.live` with automatic Let's Encrypt certificates, compresses responses (`zstd`, `gzip`) and proxies to the API. It's the only public entry point.
- **FastAPI** (`backend/`) serves the REST API. Authentication is stateless JWTs (`Authorization: Bearer`). The API validates its configuration at startup and refuses to start if it's insecure or invalid.
- **PostgreSQL 16** stores users, items, image keys (not image bytes) and saved outfits. **Alembic** owns the schema. Migrations are run explicitly; the API never runs them on startup.
- **Image files** live on the `image_data` volume. The database stores only each file's generated name.
- **Health checks:** Compose checks `db` with `pg_isready` and `api` with `GET /health`.

### Local development

The same FastAPI app runs with `uvicorn` against SQLite (`Fitch.db`) or a local PostgreSQL. Images go to `./data/images`.

### Backend module map

| File | Responsibility |
| --- | --- |
| `backend/main.py` | Creates the FastAPI app, includes the routers, defines `GET /health`, adds the upload size-limit middleware |
| `backend/db.py` | Loads `.env`, reads `DATABASE_URL`, creates the SQLAlchemy engine and sessions |
| `backend/models.py` | SQLAlchemy models: `User`, `ClothingItem`, `Outfit`, `OutfitItem` |
| `backend/schemas.py` | Pydantic request and response schemas, including item validation rules |
| `backend/auth.py` | JWT settings validation, Argon2 password hashing, token creation and verification, `get_current_user` |
| `backend/routes_auth.py` | `/auth/*`: register, login, current user, password change |
| `backend/routes_items.py` | `/items*`: item CRUD, laundry status, images, outfit generation, item deletion with outfit cleanup |
| `backend/routes_outfits.py` | `/outfits*`: saved outfit CRUD |
| `backend/images.py` | Image settings, upload validation and normalization, storage keys, file I/O |
| `backend/image_cleanup.py` | CLI that finds and fixes orphaned or missing image files |
| `backend/outfit_engine.py` | Builds and ranks TOP × BOTTOM × SHOES combinations |
| `backend/scoring.py` | Outfit scoring rules |
| `backend/colors.py` | Resolves color names and hex values to `#RRGGBB` for scoring |
| `alembic/` | Migrations (`alembic/versions/`); `env.py` takes the URL from `backend.db` |
| `tests/` | The backend test suite (see [Tests](#tests)) |

### Technology stack

Python 3.12, FastAPI, Uvicorn, SQLAlchemy 2, Pydantic 2, Alembic, PostgreSQL 16 (Psycopg 3) or SQLite, PyJWT, argon2-cffi, Pillow, Docker Compose, Caddy 2. Dependencies are listed in `requirements.txt` (runtime) and `requirements-dev.txt` (adds `pytest` and `httpx`).

## Prerequisites

| Use | You need |
| --- | --- |
| Local development with SQLite (the quickest start) | Git, **Python 3.12** (the version in the `Dockerfile` and CI; the suite also passes on 3.13) |
| Local development with PostgreSQL | The above plus **PostgreSQL 16**: a local install, or Docker to run `postgres:16` |
| Running the full Docker stack | Docker Engine and the Docker Compose v2 plugin |
| Running the PostgreSQL tests | A **disposable, empty** PostgreSQL 16 database (see [Tests](#tests)) |

On Windows, use PowerShell or Git Bash. Where commands differ, both are shown. Both the [python.org](https://www.python.org/downloads/windows/) installer and the Microsoft Store build work, including for the test suite: test subprocesses use the same interpreter as the test run (`sys.executable`).

## Quickstart

Run every command from the repository root: the default SQLite path `./Fitch.db` is relative to the current directory.

**1. Clone the repository**

```bash
git clone https://github.com/abustamante23/Fitch.git && cd Fitch
```

**2. Create and activate a virtual environment**

```bash
python3 -m venv .venv          # Windows: py -3.12 -m venv .venv
source .venv/bin/activate      # Git Bash on Windows: source .venv/Scripts/activate
```

```powershell
.venv\Scripts\Activate.ps1     # Windows PowerShell. If scripts are blocked: Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

**3. Install the dependencies.** `requirements-dev.txt` includes `requirements.txt` plus the test tools:

```bash
pip install -r requirements-dev.txt
```

**4. Create `.env` from the template.** `.env` is gitignored; never commit it.

```bash
cp .env.example .env           # PowerShell: Copy-Item .env.example .env
```

**5. Generate a JWT secret** and paste it after `JWT_SECRET_KEY=` in `.env`. The template leaves it empty on purpose, so the API won't start until you set one.

```bash
python -c "import secrets; print(secrets.token_urlsafe(64))"
```

**6. Choose a database.** The template uses SQLite (`DATABASE_URL=sqlite:///./Fitch.db`), so nothing more is needed. For PostgreSQL, see [Local PostgreSQL](#local-postgresql) and change `DATABASE_URL`.

**7. Create the schema**

```bash
python -m alembic upgrade head
python -m alembic current      # should end with "(head)"
```

**8. Start the API**

```bash
uvicorn backend.main:app --reload
```

**9. Check it:** `http://127.0.0.1:8000/health` returns `{"status":"ok"}`.

```bash
curl http://127.0.0.1:8000/health
```

In PowerShell, use `curl.exe` (plain `curl` is a different command there).

**10. Explore the API** at `http://127.0.0.1:8000/docs` (Swagger UI) or `/redoc`. For a complete session from the command line, see the [walkthrough](docs/api.md#end-to-end-walkthrough).

If the API doesn't start, see [Troubleshooting](#troubleshooting).

## Environment variables

The backend reads its configuration from environment variables, or from a `.env` file in the repository root. Values already in the environment take precedence over `.env`. Everything is validated at startup: invalid values stop the API with a clear error, and secrets are never printed.

| Variable | Purpose | Required | Default | Accepted values and validation | Used in | Security |
| --- | --- | --- | --- | --- | --- | --- |
| `DATABASE_URL` | SQLAlchemy URL for the app and Alembic | No | `sqlite:///./Fitch.db` | `sqlite:///<path>` or `postgresql+psycopg://user:password@host:5432/db`. **If unset, the app and Alembic silently use SQLite**: check with `python -m alembic current` before migrating | Local, tests (set by the test fixtures). In production, Compose builds it (see below) | Contains the database password. Keep it only in `.env` or the environment |
| `JWT_SECRET_KEY` | Signs and verifies access tokens | **Yes** | none | At least 32 bytes for HS256 (48 for HS384, 64 for HS512). No surrounding whitespace, not a known placeholder (rejects values containing `CHANGE_ME`, `EXAMPLE`, `REPLACE_WITH`, …), not repetitive (fewer than 10 distinct characters). Otherwise the API exits with `JWTConfigError` | All | **Secret.** Generate per environment; rotating it logs every user out |
| `JWT_ALGORITHM` | Token signing algorithm | No | `HS256` | `HS256`, `HS384` or `HS512` (any case). `none` and asymmetric algorithms are rejected | All (Compose sets `HS256`) | |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Access token lifetime | No | `60` | Whole number from 1 to 10080 (7 days) | All (Compose sets `60`) | Longer lifetimes widen the exposure of a stolen token |
| `IMAGE_STORAGE_DIR` | Where uploaded images are stored | No | `./data/images` in the repository | Any writable directory; created at startup. Otherwise `ImageConfigError` | Local (default), production (`/data/images`, the `image_data` volume) | Images are private; don't serve this directory directly |
| `MAX_IMAGE_UPLOAD_BYTES` | Upload size limit | No | `5242880` (5 MiB) | Whole number from 1 to 52428800 (50 MiB). Otherwise `ImageConfigError` | All (a Compose substitution with the same default) | |
| `IMAGE_STORAGE_REQUIRE_MOUNT` | Refuse to start unless `IMAGE_STORAGE_DIR` is a mounted volume | No | `false` | `true`/`false` (also `1`/`0`, `yes`/`no`, `on`/`off`). Otherwise `ImageConfigError` | Production (Compose sets `true`) | Prevents images from silently being written into a disposable container filesystem |
| `POSTGRES_PASSWORD` | Password of the production `fitch` database user. Compose passes it to the `db` container and builds `DATABASE_URL` from it | **Yes** for Compose | none (Compose refuses to start without it) | **URL-safe characters only** (no `@ : / # ?`), because it's embedded in `DATABASE_URL`. `secrets.token_urlsafe(32)` output is safe | Docker Compose only | **Secret.** In the server-side `.env` only |
| `TEST_POSTGRES_URL` | Enables the PostgreSQL tests | No | unset (those tests are skipped) | URL of an **empty, disposable** PostgreSQL database. The tests refuse to run if it has tables, and leave it empty | Tests, CI | **Never** point it at production or a database with data you need. Set it in the shell, not in `.env` |
| `SMOKE_BASE_URL` | Base URL for `.github/scripts/compose_smoke.py` | No | `http://127.0.0.1:8000` | URL | CI only | |
| `FITCH_SMOKE_EMAIL`, `FITCH_SMOKE_PASSWORD`, `FITCH_SMOKE_EMAIL_2`, `FITCH_SMOKE_PASSWORD_2` | Credentials of the two dedicated smoke-test accounts for `scripts/smoke_test.py` | No (prompted for if unset) | none | Any; passed to the API as JSON, never printed | The operator's shell when running the smoke test; the tests set their own | **Passwords:** set them only for one shell session with `read -rs` (see [Production smoke test](#production-smoke-test)), never in `.env` or a file in the repository |
| `COMPOSE_PROJECT_NAME` | Docker Compose project name, which prefixes volume names (`<project>_image_data`) | No | The directory name, lowercased (`fitch` for a `Fitch` clone) | Compose project name | CI sets a unique one per run; leave unset in production | Changing it in production points Compose at **new, empty volumes** |

### Local SQLite

The `.env.example` default. Nothing to install:

```env
DATABASE_URL=sqlite:///./Fitch.db
```

### Local PostgreSQL

Create a role and database once, as a PostgreSQL superuser (`psql`):

```sql
CREATE ROLE app_user WITH LOGIN PASSWORD 'choose-a-strong-password';
CREATE DATABASE digital_wardrobe OWNER app_user;
```

Or run PostgreSQL 16 in Docker:

```bash
docker run -d --name fitch-postgres \
  -e POSTGRES_USER=app_user -e POSTGRES_PASSWORD=choose-a-strong-password \
  -e POSTGRES_DB=digital_wardrobe \
  -p 127.0.0.1:5432:5432 -v fitch-pgdata:/var/lib/postgresql/data postgres:16
```

Then set this in `.env` and run `python -m alembic upgrade head`:

```env
DATABASE_URL=postgresql+psycopg://app_user:choose-a-strong-password@127.0.0.1:5432/digital_wardrobe
```

### Production (Docker Compose)

Production uses the database **`fitch`** and the user **`fitch`**, both fixed in `compose.yaml`.
- The server-side `.env` next to `compose.yaml` provides only `POSTGRES_PASSWORD` and `JWT_SECRET_KEY` (see [Run with Docker Compose](#run-with-docker-compose)).
- Compose builds `DATABASE_URL=postgresql+psycopg://fitch:${POSTGRES_PASSWORD}@db:5432/fitch`. It also sets `JWT_ALGORITHM=HS256`, `ACCESS_TOKEN_EXPIRE_MINUTES=60`, `IMAGE_STORAGE_DIR=/data/images` and `IMAGE_STORAGE_REQUIRE_MOUNT=true`.
- `${VAR:?…}` makes Compose stop with an error if `POSTGRES_PASSWORD` or `JWT_SECRET_KEY` is missing.
- `.env` never goes into the image: `.dockerignore` excludes it.

## Databases and migrations

All schema changes go through Alembic. Don't create or change tables manually.

```bash
python -m alembic upgrade head     # apply all migrations
python -m alembic current          # current revision; "(head)" when up to date
python -m alembic history          # all revisions
python -m alembic check            # "No new upgrade operations detected." when models and migrations agree
```

Revisions: `20261013_0001` (initial schema) → `20261029_0002` (`users.updated_at`) → `20261124_0003` (image keys).

### `users.updated_at` migration note

Revision `20261029_0002` manages `users.updated_at`. If a database already has that column from the old standalone SQL script, the migration detects it, validates its type, fills null values and enforces the final non-null state.

### Upgrading an existing database

For any database that already holds data:

1. **Back up first:**
   ```bash
   pg_dump --format=custom --file="backup_$(date +%Y%m%d_%H%M).dump" "postgresql://app_user:PASSWORD@HOST:5432/digital_wardrobe"
   ```
   In production, use [Backup and restore](#backup-and-restore).
2. **Check where it is:** `python -m alembic current`, with `DATABASE_URL` pointing at that database.
3. **Upgrade:** `python -m alembic upgrade head`.
4. **Verify:** `alembic current` ends with `(head)`, and `alembic check` reports no changes.

**Never drop, truncate or recreate an existing database to work around a migration failure.** Stop, keep the backup, and fix the migration. To restore: `pg_restore --clean --if-exists --dbname=... backup_file.dump`.

### Changing the schema

1. Change the models in `backend/models.py`.
2. Generate a migration: `python -m alembic revision --autogenerate -m "short description"`.
3. **Review the generated file.** Autogenerate can miss or misdetect changes, such as renames, server defaults and data backfills.
4. Apply it locally (`python -m alembic upgrade head`) and run the tests. `tests/test_migrations.py` fails if the models and migrations disagree.
5. Commit the model change and the migration together.

In production, migrations are applied as an explicit release step, after a backup (see [Releasing an update](#releasing-an-update)).

### Migration `20261124_0003` and data loss

This migration replaces the free-text `clothing_items.image_uri` column with `image_key`.

- **Upgrading permanently deletes every existing `image_uri` value.**
  - Those values were client-supplied strings, in practice Android device-local paths that never referred to server files.
  - The migration logs how many it discards.
  - The backup is the only copy of them.
- **The downgrade can't restore them.**
  - It re-creates `image_uri` only for items with a server-stored image (`/items/{id}/image?key=<image_key>`), and `NULL` elsewhere.
  - Upgrading again reads the key back from that value, so server-stored images survive a downgrade followed by an upgrade.
  - Migrations never touch image files.

## Authentication and JWT configuration

- **Passwords** are hashed with Argon2id and stored only as `users.password_hash`, which is never returned.
- **Access tokens** are HMAC-signed JWTs with the required claims `sub` (user id), `token_type` (`access`) and `exp`.
- **Rejected tokens** (`401`): expired, unsigned (`alg: none`), signed with another key or algorithm, or referring to a deleted user.

How clients authenticate is in [docs/api.md](docs/api.md#authentication).

### JWT secret configuration

`JWT_SECRET_KEY`, `JWT_ALGORITHM` and `ACCESS_TOKEN_EXPIRE_MINUTES` are validated when `backend.auth` is imported (rules in [Environment variables](#environment-variables)). With an insecure configuration, `uvicorn backend.main:app` **refuses to start** with a `JWTConfigError` explaining the problem; the error never prints the secret.

- **Generate** the secret with `python -c "import secrets; print(secrets.token_urlsafe(64))"`. The output is URL-safe, so it's safe in `.env` files and Compose.
- **Use a different secret in every environment.** Never commit one: `.env` is gitignored, and only `.env.example`, with an empty value, is tracked.
- **Rotating the secret** invalidates every issued token, so all users have to log in again. There's no refresh token.
- **Alembic doesn't import `backend.auth`**, so migrations run without a JWT secret.

### Secrets in production

- Set `JWT_SECRET_KEY` (and `POSTGRES_PASSWORD`) only in the server-side `.env`, never in the `Dockerfile`, `compose.yaml` or the repository. `compose.yaml` uses `${JWT_SECRET_KEY:?…}`, so a missing value fails immediately.
- Restrict the file: `chmod 600 .env`, owned by the deploy user.
- If the API container keeps restarting after a deploy, check `docker compose logs api` for `JWTConfigError` or `ImageConfigError`.

## API summary

The full endpoint reference is in **[docs/api.md](docs/api.md)**: every endpoint, with request and response examples, status codes, errors and a `curl` walkthrough. FastAPI also generates `/docs`, `/redoc` and `/openapi.json` from the code.

The sections below link earlier references (pull requests and issue comments) to their new places.

### Wardrobe items

Item endpoints, field validation and laundry status: [docs/api.md: Wardrobe items](docs/api.md#wardrobe-items).

### Wardrobe images

Upload, download and removal: [docs/api.md: Wardrobe images](docs/api.md#wardrobe-images). Storage and operations: [Image storage](#image-storage) below.

### Requirements for the Android app

[docs/api.md: Requirements for the Android app](docs/api.md#requirements-for-the-android-app): base URL, bearer tokens, relative `image_uri` values loaded with the token, the item and photo upload flow, and [using outfit recommendations in the app](docs/api.md#outfit-recommendations-in-the-app). The app's base URL comes from `app/build.gradle.kts` and defaults to `https://api.fitch.live/` (see [Android app](#android-app)).

### Outfit APIs

Generation (`GET /items/outfits`) and saved outfits (`/outfits`): [docs/api.md: Outfit generation](docs/api.md#outfit-generation) and [docs/api.md: Saved outfits](docs/api.md#saved-outfits).

### Outfit generation

`GET /items/outfits` returns up to 10 ranked TOP + BOTTOM + SHOES outfits from the caller's clean items. OUTERWEAR is never used. Each outfit has a raw `score`, `item_ids` and `items` (always top, bottom, shoes by position), plus the original compatibility fields. The full contract, ordering, empty result and performance figures are in [docs/api.md: Outfit generation](docs/api.md#outfit-generation).

### Colors

Supported color names, aliases, hex formats and the unknown-color fallback: [docs/api.md: Colors](docs/api.md#colors).

### Saved outfits and item deletion

Deleting an item removes it from saved outfits and deletes outfits left empty, in one transaction. The tested concurrency behavior is in [docs/api.md: Saved outfits and item deletion](docs/api.md#saved-outfits-and-item-deletion).

## Image storage

Clothing images are private files on the server. The API endpoints are in [docs/api.md](docs/api.md#wardrobe-images).

### How images are stored

- **Validation:**
  - Uploads are decoded with Pillow, and only real JPEG, PNG and WebP files are accepted. The format comes from the content, not the filename or `Content-Type`.
  - Images over 50 megapixels are rejected before decoding.
  - Uploads over `MAX_IMAGE_UPLOAD_BYTES` are rejected with `413` while being received, without trusting `Content-Length`.
- **Normalization:**
  - The EXIF orientation is applied, then the image is re-encoded **without metadata** (EXIF including GPS, XMP, text chunks). The color profile is kept.
  - Images over 2048 px on the long side are downscaled.
- **Filenames:** `<random UUID>.<jpg|png|webp>`, chosen by the server. The uploaded filename is never used. Only names in exactly that format are ever read or deleted, which rules out path traversal.
- **Database:** `clothing_items.image_key` stores only the filename; image bytes are never stored in the database. `image_uri` is computed for each response.
- **Location:** `IMAGE_STORAGE_DIR` (`/data/images` on the `image_data` volume in Docker). There's no static file route: images are only served through the authenticated endpoint.
- **Consistency:**
  - A new file is fully written (temporary file, `fsync`, atomic rename) before the database transaction. The transaction locks the item row, swaps the key and commits.
  - The previous file is deleted only after the commit, and a new file whose commit fails is deleted immediately.
  - Concurrent uploads to one item are serialized: the last commit wins, and no referenced file is ever deleted.
- **Caddy:** it has no request body limit by default. If you add a `request_body` `max_size`, keep it above `MAX_IMAGE_UPLOAD_BYTES`.

### Cleanup command

Normal operation leaves no orphaned files. A crash between a commit and a file delete can leave some behind, and this command finds and fixes them:

```bash
docker compose run --rm api python -m backend.image_cleanup                    # dry run: report only
docker compose run --rm api python -m backend.image_cleanup --delete           # remove orphaned and stale temp files
docker compose run --rm api python -m backend.image_cleanup --clear-missing    # clear references to missing files
```

Locally: `python -m backend.image_cleanup [--delete] [--clear-missing] [--min-age-minutes 60]`.

It reports four kinds of problem:
- **Orphaned files:** no item references them.
- **Stale temporary files:** `.upload-*.tmp`, left by an interrupted upload.
- **Missing files:** items whose file doesn't exist (`--clear-missing` sets their `image_uri` back to `null`).
- **Unrecognized entries:** only reported, never deleted.

Safety rules:
- Without `--delete` or `--clear-missing`, it's a dry run.
- Files modified within `--min-age-minutes` (default 60) are skipped.
- Each file is re-checked against the database before it's deleted.
- Symlinks are never followed.

Exit codes: `0` nothing to fix, `1` problems found or not all fixed, `2` error. A scheduled run is a writer: releases and backups pause it ([Stop all writers](#stop-all-writers)). A weekly cron example:

```cron
0 4 * * 0  cd /path/to/Fitch && docker compose run --rm api python -m backend.image_cleanup --delete >> /var/log/fitch-image-cleanup.log 2>&1
```

## Run with Docker Compose

`compose.yaml` defines three services:
- **`api`:** built from the `Dockerfile` (Python 3.12, non-root uid 10001, Uvicorn with 1 worker). Published only on `127.0.0.1:8000`.
- **`db`:** `postgres:16`, data in the `postgres_data` volume. No host port.
- **`caddy`:** `caddy:2`, HTTPS for `api.fitch.live` on ports 80 and 443 (TCP) and 443 (UDP, HTTP/3). Certificates are kept in `caddy_data`, configuration in `caddy_config`.

Images are stored in the `image_data` volume at `/data/images`. Compose sets `IMAGE_STORAGE_REQUIRE_MOUNT=true`, so the API refuses to start without that volume rather than writing images into the container filesystem.

**1. Create `.env` next to `compose.yaml`.** It's gitignored and excluded from the image:

```env
POSTGRES_PASSWORD=<output of: python3 -c "import secrets; print(secrets.token_urlsafe(32))">
JWT_SECRET_KEY=<output of: python3 -c "import secrets; print(secrets.token_urlsafe(64))">
```

On a server, `chmod 600 .env`.

**2. First-time setup:**

```bash
docker compose build
docker compose run --rm api alembic upgrade head   # starts db, waits until healthy, creates the schema
docker compose up -d
docker compose ps                                   # db and api should become "healthy"
```

**Migrations never run automatically** when the container starts, so a deploy can't upgrade the database without the backup step. To run the stack locally without Caddy, as CI does: `docker compose up -d db api`.

**Volume names** are `<project>_<volume>`. The project defaults to the directory name, lowercased: `fitch_postgres_data`, `fitch_image_data` for a `Fitch` clone. Check with `docker volume ls`.

> **Never run `docker compose down -v` in production.** `-v` deletes the volumes: the database, every uploaded image and the TLS certificates. `docker compose down` (without `-v`) and `docker compose up -d` keep them.

Updating an existing deployment: [Releasing an update](#releasing-an-update).

## Tests

Install the dependencies (`pip install -r requirements-dev.txt`), then run **the whole suite** from the repository root:

```bash
python -m pytest -q
```

The tests use temporary SQLite databases and image directories, and generate a random JWT secret per run. They need no `.env` and never touch `Fitch.db` or `data/images`.

| File | What it covers |
| --- | --- |
| `tests/test_api.py` | Registration, login, passwords, ownership, saved-outfit CRUD |
| `tests/test_auth_security.py` | JWT configuration and startup checks, token verification, authentication on every protected route |
| `tests/test_items.py` | Item retrieval, validation, status filter, ownership, update, delete |
| `tests/test_images.py`, `tests/test_image_cleanup.py` | Image upload, validation, storage, serving, concurrency, cleanup command |
| `tests/test_outfit_generation.py` | Color resolution, scoring equivalence, ranking, generation API contract, legacy rows |
| `tests/test_outfit_integrity.py` | Item deletion versus saved outfits, rollback, outfit-creation locking, consistent outfit reads, **PostgreSQL concurrency** |
| `tests/test_legacy_items.py` | Older rows with `NULL` columns: response defaults on every item endpoint, no writes on read, status filter and generation |
| `tests/test_migrations.py` | Alembic head, models versus schema, data preserved on upgrade |
| `tests/test_smoke_script.py` | `scripts/smoke_test.py` against a local server: passes on a correct API, **fails** on a wrong status or value expectation and on a cross-user leak, always cleans up, handles special characters in passwords |
| `tests/test_docs.py` | `docs/api.md` and this README agree with the code: routes, status codes, authentication, example payloads, environment variables |

Run one file, or one test, with:

```bash
python -m pytest -q tests/test_outfit_generation.py
python -m pytest -q tests/test_docs.py
python -m pytest -q tests/test_items.py -k status
```

### PostgreSQL tests

Several tests also run on PostgreSQL when `TEST_POSTGRES_URL` points at an **empty, disposable** PostgreSQL 16 database:
- migrations;
- generation;
- outfit integrity;
- **the row-locking concurrency tests**, which only run on PostgreSQL. SQLite has no row locks, so SQLite runs can't verify those guarantees.

```bash
TEST_POSTGRES_URL=postgresql+psycopg://app_user:password@127.0.0.1:5432/fitch_test python -m pytest -q
```

```powershell
$env:TEST_POSTGRES_URL = "postgresql+psycopg://app_user:password@127.0.0.1:5432/fitch_test"; python -m pytest -q
```

- **Disposable database only:** the tests **refuse to run if that database has tables** and leave it empty afterwards. Still, never point it at production or at a database with data you need: the tests create and drop the whole schema.
- **Set it in the shell** for the test run, not in `.env`.
- **Without it**, the PostgreSQL variants are reported as skipped (`TEST_POSTGRES_URL is not set`).

### Expected skips

- `test_symlinks_are_never_followed_or_deleted` is skipped on Windows, where creating symlinks needs extra privileges. It runs in CI on Linux.
- All PostgreSQL variants are skipped without `TEST_POSTGRES_URL`.
- In CI (Linux, PostgreSQL), **nothing is skipped**.

## Continuous integration

`.github/workflows/backend-validation.yml` runs on:
- every pull request to `main`;
- **every push to `main`**, including merges;
- manually: `gh workflow run backend-validation.yml --ref <branch>`, or the "Run workflow" button on GitHub's Actions tab.

**Concurrency:**
- A new push to a pull request cancels that pull request's previous, superseded run.
- Every push to `main` and every manual run gets its own concurrency group. It's never cancelled or queued behind another run, and never cancels one, so every commit on `main` gets a complete result.

It has two jobs:

| Job | Steps |
| --- | --- |
| **Test suite (SQLite + PostgreSQL 16)** | A throwaway PostgreSQL 16 service container, then: the PostgreSQL migration tests (exactly 7, none skipped); Alembic upgrade, check, downgrade and re-upgrade; the PostgreSQL outfit integrity and concurrency tests (exactly 23, none skipped); then the full suite |
| **Docker image and Compose stack** | Builds the production image, then checks: the API refuses to start without the image volume; migrations run; `db` and `api` start (**never Caddy**); `/health`, image uploads and concurrent replacements work; images persist when containers are recreated |

**Isolation:**
- CI uses only disposable credentials, generated per run and masked.
- Every Compose project, volume and network is unique to the run.
- No production secrets, no TLS certificates, no connection to the Droplet, and **nothing is deployed**.

Results are in the run's job summary. With the GitHub CLI: `gh run list --workflow backend-validation.yml`, then `gh run view <id>`.

## Android app

The Android app (`app/`) is written in **Java**; the Gradle build scripts use the Kotlin DSL (`*.gradle.kts`). It uses Jetpack Navigation, Retrofit/OkHttp with Gson, and CameraX, and has separate portrait and landscape layouts (`res/layout-land/`). Build it with `./gradlew assembleDebug` (Windows: `gradlew.bat assembleDebug`) and run its unit tests with `./gradlew test`.

### Android Backend Connectivity (FE-01)

The Android application dynamically configures the backend base URL via Gradle `buildConfigField` in `app/build.gradle.kts`, removing any hardcoded URLs from `ApiClient.java`.

#### Configurations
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

### Camera Integration & Virtual World

The application supports both camera integration methods covered in the course slides (`22_CameraAndSensors.pptx`):

1. **In-App CameraX Capture (`CameraXDialog`)**:
   - Built using Jetpack CameraX (`androidx.camera:camera-core`, `camera-camera2`, `camera-lifecycle`, `camera-view`).
   - Features in-app live camera preview (`PreviewView`), front/rear camera lens switching (`ProcessCameraProvider`, `CameraSelector`), and picture capture (`ImageCapture`).
2. **System Camera App Intent (`MediaStore.ACTION_IMAGE_CAPTURE`)**:
   - Launches the system camera application via implicit intent and receives captured photo file URIs via `FileProvider`.

#### Emulator Virtual Scene (3D Virtual World)
To display the 3D Virtual World (Virtual Scene) instead of the default emulated green mascot figure in the Android Emulator:
- In `~/.android/avd/<AVD_NAME>.avd/config.ini`, both front and rear camera options have been set to `virtualscene`:
  ```ini
  hw.camera.back=virtualscene
  hw.camera.front=virtualscene
  ```
- In the Android Emulator camera view, hold **Alt** (or **Shift**) and use **WASD** keys to move around the 3D Virtual Scene world.

## DigitalOcean deployment

### Production server

Production runs on one DigitalOcean Droplet: Ubuntu 24.04 LTS, 1 vCPU, about 2 GB of RAM, **no swap**, a 48 GB disk, Docker Engine with the Compose plugin, and a DigitalOcean Cloud Firewall (UFW is inactive). `api.fitch.live` points at it, and Caddy terminates HTTPS.

- **CPU:** the one vCPU is shared by Caddy, the API (one worker) and PostgreSQL. Very large outfit generations or several concurrent users can saturate it.
- **Memory and disk:** with no swap, a Docker build can run out of memory. Check `free -h` and `df -h /` before builds, backups and releases, and run one build at a time.
- Don't change the Droplet, swap or firewall as part of a release.

### Firewall

The Droplet uses a **DigitalOcean Cloud Firewall**, not UFW. These are the recommended inbound rules; compare them with the rules actually configured in the DigitalOcean control panel.

| Protocol | Port | Purpose | Sources |
| --- | --- | --- | --- |
| TCP | 22 | SSH | Trusted administrator IP addresses only |
| TCP | 80 | HTTP: Let's Encrypt validation and the redirect to HTTPS | Public |
| TCP | 443 | HTTPS | Public |
| UDP | 443 | HTTP/3 (optional) | Public |
| TCP | 8000 | FastAPI | **Never public**: bound to `127.0.0.1` and reached only through Caddy |
| TCP | 5432 | PostgreSQL | **Never public**: not published on the host at all |

### First deployment

For a new Ubuntu 24.04 Droplet. **The existing production server is already set up; to update it, use [Releasing an update](#releasing-an-update).** These steps follow the repository configuration (`compose.yaml`, `Dockerfile`, `Caddyfile`) but haven't been run on a new Droplet.

1. **DNS:** an `A` record for `api.fitch.live` pointing to the Droplet's public IPv4 address. It must resolve before Caddy can get a certificate: `dig +short api.fitch.live`.
2. **Firewall:** attach a Cloud Firewall with the [rules above](#firewall).
3. **Docker:** install Docker Engine and the Compose plugin following [docs.docker.com/engine/install/ubuntu](https://docs.docker.com/engine/install/ubuntu/), then check `docker compose version`.
4. **Code:** clone into a directory named `Fitch` (which makes the Compose project `fitch`) and check out the approved commit:
   ```bash
   git clone https://github.com/abustamante23/Fitch.git && cd Fitch && git checkout --detach <approved-commit-sha>
   ```
5. **Secrets:** create `.env` as shown in [Run with Docker Compose](#run-with-docker-compose), then `chmod 600 .env`. Never paste these values into tickets, chat or logs.
6. **Build, migrate and start:**
   ```bash
   docker compose build
   docker compose run --rm api alembic upgrade head
   docker compose up -d
   docker compose ps                                  # db and api "healthy", caddy running
   ```
7. **Verify from outside the Droplet**, with certificate validation (never `-k`):
   ```bash
   curl --fail --silent --show-error https://api.fitch.live/health    # {"status":"ok"}
   ```
   Then run the [production smoke test](#production-smoke-test). Ports 8000 and 5432 must not be reachable from outside: `nc -zv -w3 <droplet-ip> 8000` should fail.

## Releasing an update

**Only deploy a reviewed commit on `main` whose CI run passed.** Run every step on the Droplet in the deployment checkout (`~/Fitch`), in one shell, because later steps use variables set in step 2.

> **Verification status:** the release, backup, restore and rollback procedures were written from the repository configuration and reviewed, but haven't been run end to end against production. Before relying on them, try them once on a disposable Docker host: a separate clone (such as `fitch-rehearsal`) with a throwaway `.env`, never starting Caddy.

1. **Check the release.** Note the full commit SHA of the approved release, and confirm its CI run passed: `gh run list --workflow backend-validation.yml --branch main --limit 10`. Read the release's notes for migrations, and check `df -h /` and `free -h`.
2. **Record the running version and keep its image for rollback:**
   ```bash
   cd ~/Fitch
   export PREVIOUS_COMMIT=$(git rev-parse HEAD)
   export PREVIOUS_REVISION=$(docker compose exec -T db psql -U fitch -d fitch -Atc 'SELECT version_num FROM alembic_version')
   docker tag "$(docker inspect --format '{{ .Image }}' "$(docker compose ps --quiet api)")" fitch-api-rollback
   echo "previous commit $PREVIOUS_COMMIT, database revision $PREVIOUS_REVISION"   # write these down
   ```
3. **Build the new image** while the old version keeps serving:
   ```bash
   git fetch origin && git checkout --detach <full-approved-commit-sha>
   docker compose build api
   ```
   If the build fails, nothing has changed: `git checkout --detach "$PREVIOUS_COMMIT"` and investigate.
4. **Start maintenance:** [stop all writers](#stop-all-writers). The API stays offline until step 7, and Caddy answers `502` meanwhile. **Don't restart the old version once a migration may have changed the schema.**
5. **Back up:** run the [backup](#backup), which also verifies it. If the release contains migrations that change or delete data, [copy it off the Droplet](#store-backups-off-the-droplet) before continuing.
6. **Migrate and verify the database**, with the new image:
   ```bash
   docker compose run --rm --no-deps api alembic upgrade head
   docker compose run --rm --no-deps api alembic current     # must end with "(head)"
   docker compose run --rm --no-deps api alembic check       # the schema matches the release's models
   ```
   `alembic/env.py` runs all pending migrations in one transaction, so on PostgreSQL a failed upgrade normally rolls back completely. Check the revision either way.
7. **Start the new version:** `docker compose up -d --no-build --wait --wait-timeout 180 api`. `--wait` fails if the health check doesn't pass.
8. **Check it** from your own machine: the `/health` request from [First deployment](#first-deployment), then the [production smoke test](#production-smoke-test). **Any failure here is a failed release.**
9. **End maintenance:** restore the paused cron entries (`crontab ~/crontab.before`), record the release with `echo "$(date -u +%FT%TZ) commit=$(git rev-parse HEAD)" >> ~/fitch-releases.log`, and keep the backup until the next successful release.

### What to do when something fails

| Failed during | What to do |
| --- | --- |
| Steps 1–3 (before maintenance) | Nothing changed and the old version is serving. `git checkout --detach "$PREVIOUS_COMMIT"`, investigate, and start again later |
| Step 4 or 5 (database not migrated) | Fix the problem and retry the backup, or abandon the release: `git checkout --detach "$PREVIOUS_COMMIT"`, `docker compose start api` (restarts the old, stopped container), restore the cron entries, then run the health check |
| Step 6 (migrations) | **Keep the API offline.** Fix forward only if every migration was applied and the checks in step 6 pass. Otherwise [restore the backup](#restore), then [roll back the application](#roll-back-the-application). Never start the old version on a schema it doesn't match |
| Step 7 or 8 (new version unhealthy, smoke test failed) | `docker compose stop api`. If the release had no migrations, [roll back the application](#roll-back-the-application). If it migrated, [restore the backup](#restore) first, unless that migration's notes say the old version works with the new schema, then roll back |

### Roll back the application

Switches the API back to the image tagged in step 2, with the configuration it ran with. **If a [restore](#restore) is needed, it must have completed first.** The block starts the API only if every check passes; if it stops, the API stays offline.

```bash
bash -euo pipefail <<'EOF'
fail() { echo "STOP: $*" >&2; exit 1; }
cd ~/Fitch
: "${PREVIOUS_COMMIT:?set it from release step 2}" "${PREVIOUS_REVISION:?set it from release step 2}"
docker compose stop api
git checkout --detach "$PREVIOUS_COMMIT"
docker tag fitch-api-rollback "$(docker compose config --images | grep -- '-api$')"
CURRENT=$(docker compose exec -T db psql -U fitch -d fitch -Atc 'SELECT version_num FROM alembic_version')
[ "$CURRENT" = "$PREVIOUS_REVISION" ] || fail "database is at $CURRENT, the previous version expects $PREVIOUS_REVISION: restore the backup first"
docker compose run --rm --no-deps api alembic check || fail "the schema doesn't match the previous version: restore the backup"
docker compose run --rm --no-deps api python -m backend.image_cleanup || fail "image references and files don't match: investigate or restore"
docker compose up -d --no-build --wait --wait-timeout 180 api
EOF
```

Then run the health check and the [production smoke test](#production-smoke-test), and restore the cron entries.

### Production smoke test

`scripts/smoke_test.py` checks a deployed API end to end, using only the Python standard library. It logs in as two dedicated smoke-test accounts, creates, checks and deletes its own data (names start with `smoke-test`), and covers authentication, items, image upload and download (including `401` without a token and `404` for the other user), generation, saved outfits, cross-user access and deletion integrity. Every check asserts the exact status and data. Cleanup runs even after a failure. TLS certificates are always verified. Exit codes: `0` passed, `1` a check failed, `2` configuration or connection error.

**One-time setup:** create two dedicated smoke-test accounts with addresses you control (never real users' accounts), and keep the passwords in a password manager:

```bash
python3 scripts/smoke_test.py --register     # prompts for both emails and passwords; passwords aren't echoed
```

**After each deployment**, from your machine in a checkout of the repository:

```bash
python3 scripts/smoke_test.py                 # prompts, or reads FITCH_SMOKE_EMAIL(_2) / FITCH_SMOKE_PASSWORD(_2)
```

To set the variables for one shell session only (`read -rs` doesn't echo and doesn't enter your shell history):

```bash
read -r FITCH_SMOKE_EMAIL; read -rs FITCH_SMOKE_PASSWORD; read -r FITCH_SMOKE_EMAIL_2; read -rs FITCH_SMOKE_PASSWORD_2
export FITCH_SMOKE_EMAIL FITCH_SMOKE_PASSWORD FITCH_SMOKE_EMAIL_2 FITCH_SMOKE_PASSWORD_2
```

Against a disposable server, add `--base-url http://127.0.0.1:8000`. `tests/test_smoke_script.py` runs it that way. Image persistence isn't covered by the script: after `docker compose restart api`, download an image that existed before the restart.

## Backup and restore

The database holds the image keys and the `image_data` volume holds the files, so **back them up together, with all writers stopped, and restore them together.** A backup contains personal data (emails, password hashes, photos) and the production `.env`: keep it access-restricted and encrypted at rest.

### Stop all writers

The API is the only process that writes to the database and the image files, apart from the [image cleanup command](#cleanup-command) if it's scheduled.

```bash
cd ~/Fitch
crontab -l > ~/crontab.before 2>/dev/null || : > ~/crontab.before
grep -v 'backend.image_cleanup' ~/crontab.before | crontab -     # pause scheduled cleanup
docker compose stop api
docker compose exec -T db psql -U fitch -d fitch -Atc \
  "SELECT count(*) FROM pg_stat_activity WHERE datname = 'fitch' AND pid <> pg_backend_pid()"   # must print 0
```

PostgreSQL keeps running: the backup needs it. Writers stay stopped until the backup has been created and verified. For a standalone backup, resume afterwards with `docker compose start api` and `crontab ~/crontab.before`. During a release, resume only at step 7.

### Backup

Creates one backup set (database dump, image archive, `.env` and the database revision) and verifies it: the files are readable, and **every image the database references is in the archive.**

```bash
bash -euo pipefail <<'EOF'
fail() { echo "STOP: $*" >&2; exit 1; }
cd ~/Fitch
[ -z "$(docker compose ps --quiet api)" ] || fail "the API is running: stop all writers first"
IMAGE_VOLUME=$(docker inspect --format '{{ range .Mounts }}{{ if eq .Destination "/data/images" }}{{ .Name }}{{ end }}{{ end }}' "$(docker compose ps --all --quiet api)")
[ -n "$IMAGE_VOLUME" ] || fail "cannot find the api container's image volume"
umask 077
B=~/fitch-backups/$(date -u +%Y%m%dT%H%M%SZ)
mkdir -p "$B"
docker compose exec -T db pg_dump -U fitch -d fitch --format=custom > "$B/db.dump"
[ -s "$B/db.dump" ] || fail "the database dump is empty"
docker run --rm -v "$IMAGE_VOLUME:/data:ro" -v "$B:/backup" --entrypoint sh postgres:16 -euc \
  "tar --numeric-owner -czpf /backup/images.tar.gz -C /data . && chown $(id -u):$(id -g) /backup/images.tar.gz"
cp .env "$B/env"
docker compose exec -T db psql -U fitch -d fitch -Atc 'SELECT version_num FROM alembic_version' > "$B/REVISION"
(cd "$B" && sha256sum db.dump images.tar.gz env REVISION > SHA256SUMS)
docker compose exec -T db pg_restore --list < "$B/db.dump" > /dev/null || fail "the database dump isn't readable"
docker run --rm -v "$B:/backup:ro" --entrypoint tar postgres:16 -tzf /backup/images.tar.gz \
  | sed -e 's#^\./##' -e '/^$/d' | sort > "$B/images.list"
docker compose exec -T db psql -U fitch -d fitch -Atc \
  "SELECT image_key FROM clothing_items WHERE image_key IS NOT NULL ORDER BY 1" > "$B/referenced-keys"
MISSING=$(grep -vxF -f "$B/images.list" "$B/referenced-keys" || true)
[ -z "$MISSING" ] || fail "referenced images are missing from the archive"
echo "backup verified: $B"
EOF
```

- GNU `tar` from the `postgres:16` image keeps numeric owners and modes: image files are uid `10001`, mode `0640`.
- `compose.yaml` and `Caddyfile` aren't copied: they come from the deployed commit in git.
- `env` holds the production secrets. You can delete it from off-Droplet copies if `POSTGRES_PASSWORD` and `JWT_SECRET_KEY` are kept in a password manager, **but restoring then requires those values.**

### Store backups off the Droplet

A backup on the Droplet's own disk doesn't survive losing the Droplet. From your own machine:

```bash
scp -r <user>@<droplet>:fitch-backups/<TIMESTAMP> ./fitch-backup-<TIMESTAMP>
(cd ./fitch-backup-<TIMESTAMP> && sha256sum --check --strict SHA256SUMS)
```

Keep copies on encrypted, access-restricted storage. DigitalOcean Droplet backups are an extra safeguard, not a replacement, because they aren't coordinated with the API.

### Restore

Restores the database and the images **from one backup set**. It's destructive, so **keep the API and all writers stopped from start to finish, and never start the API after a partial restore.**

1. **Prepare:** [stop all writers](#stop-all-writers), then take a fresh [backup](#backup) of the current state, so the restore itself can be undone.
2. **Check the backup set:**
   ```bash
   export RESTORE_FROM=~/fitch-backups/<TIMESTAMP>
   (cd "$RESTORE_FROM" && sha256sum --check --strict SHA256SUMS)
   ```
3. **Restore the database**, all or nothing:
   ```bash
   docker compose exec -T db pg_restore --clean --if-exists --single-transaction --exit-on-error \
     -U fitch -d fitch < "$RESTORE_FROM/db.dump"
   docker compose exec -T db psql -U fitch -d fitch -Atc 'SELECT version_num FROM alembic_version'   # must match $RESTORE_FROM/REVISION
   ```
   If `pg_restore` fails, its single transaction rolled back and the database is unchanged. If `pg_restore` succeeded but the revision doesn't match, the database **has already been restored** from this backup set. Either way, keep the API offline and investigate.
4. **Restore the images:** extract them into a staging volume first, then replace the live volume's contents:
   ```bash
   bash -euo pipefail <<'EOF'
   cd ~/Fitch
   IMAGE_VOLUME=$(docker inspect --format '{{ range .Mounts }}{{ if eq .Destination "/data/images" }}{{ .Name }}{{ end }}{{ end }}' "$(docker compose ps --all --quiet api)")
   [ -n "$IMAGE_VOLUME" ] || { echo "STOP: cannot find the image volume" >&2; exit 1; }
   docker volume rm fitch_image_restore > /dev/null 2>&1 || true    # discard any staging volume left by an earlier failed attempt
   docker volume create fitch_image_restore > /dev/null
   [ -z "$(docker run --rm -v fitch_image_restore:/stage --entrypoint ls postgres:16 -A /stage)" ] || { echo "STOP: the staging volume isn't empty" >&2; exit 1; }
   docker run --rm -v fitch_image_restore:/stage -v "$RESTORE_FROM:/backup:ro" --entrypoint tar postgres:16 \
     --numeric-owner -xzpf /backup/images.tar.gz -C /stage
   docker run --rm -v fitch_image_restore:/stage:ro -v "$IMAGE_VOLUME:/data" --entrypoint sh postgres:16 -euc \
     'find /data -mindepth 1 -delete && cp -a /stage/. /data/ && chown 10001 /data && chmod 750 /data'
   docker volume rm fitch_image_restore > /dev/null
   EOF
   ```
   If this fails after step 3 succeeded, keep the API offline and retry it, or restore the step 1 backup (database and images) to return to the state before the restore.
5. **Check compatibility** with the version you're about to start:
   ```bash
   docker compose run --rm --no-deps api alembic current                    # must end with "(head)"
   docker compose run --rm --no-deps api alembic check                      # the schema matches the models
   docker compose run --rm --no-deps api python -m backend.image_cleanup    # exit code 0: image references and files match
   ```
   If a check fails, the backup is from a different version: keep the API offline, and restore a matching backup or [roll back the application](#roll-back-the-application). **After a failed release, skip this step and run [Roll back the application](#roll-back-the-application)**, which does the same checks with the previous image.
6. **Only if step 5 passed:** `docker compose up -d --no-build --wait --wait-timeout 180 api`, then the health check and [production smoke test](#production-smoke-test), then `crontab ~/crontab.before`.

## Troubleshooting

| Symptom | Likely cause and fix |
| --- | --- |
| API exits at startup with `JWTConfigError` | `JWT_SECRET_KEY` is missing, too short, a placeholder or repetitive. Generate one as shown in the [Quickstart](#quickstart) |
| API exits with `ImageConfigError` | Invalid `MAX_IMAGE_UPLOAD_BYTES` or `IMAGE_STORAGE_REQUIRE_MOUNT`, an unwritable `IMAGE_STORAGE_DIR`, or (in Compose) the `image_data` volume isn't mounted |
| `no such table` / `relation ... does not exist` | Migrations haven't been run: `python -m alembic upgrade head` (Compose: `docker compose run --rm api alembic upgrade head`) |
| Migrations applied to the wrong database | `DATABASE_URL` wasn't set, so the SQLite default was used. Check `python -m alembic current` first |
| `sqlite3.OperationalError: unable to open database file` | The command isn't running from the repository root, or the SQLite path doesn't exist. On Windows, use a Windows-style path in `DATABASE_URL` |
| Compose: `Set POSTGRES_PASSWORD` / `Set JWT_SECRET_KEY` | The server-side `.env` is missing or incomplete |
| `api` shown as `unhealthy` | `GET /health` isn't answering. Check `docker compose logs api` |
| `401` on every request | Missing `Bearer ` prefix, expired token (log in again), or the server's `JWT_SECRET_KEY` changed |
| Images download with `401` | The image request didn't include the `Authorization` header |
| Caddy can't get a certificate | DNS for `api.fitch.live` doesn't point to the Droplet yet, or ports 80/443 are blocked by the Cloud Firewall. See `docker compose logs caddy` |
| Builds fail or the server becomes unresponsive | Out of memory (no swap) or disk. Check `free -h`, `df -h /`, `docker system df` |
| `curl` behaves strangely in PowerShell | Use `curl.exe`, or Git Bash |
| PostgreSQL tests are skipped | `TEST_POSTGRES_URL` isn't set (expected without it) |
| Every PostgreSQL connection is very slow (seconds or minutes), mostly on Windows | The URL uses `localhost`, which can resolve to IPv6 `::1` first while PostgreSQL (or the Docker port mapping `127.0.0.1:5432`) listens only on IPv4. Use `127.0.0.1` in `DATABASE_URL` and `TEST_POSTGRES_URL`, as in the examples |

## Known limitations

Tracked limitations, with the issue that owns each one.

**Still open in Issue 12 (#15):**
1. **Disposable Docker rehearsal** of the release, backup, restore and rollback procedures (phase 2, PR #42). Deferred until after the course submission. [Tracking comment](https://github.com/abustamante23/Fitch/issues/15#issuecomment-7230158060).
2. **Production checks by the owner** (phase 3): the read-only `NULL`-column count, the actual database revision and pending migrations, resource headroom, the actual Cloud Firewall rules, backup readiness, and production performance measurements.

**Fixed in #15 phase 1** (no longer limitations):
- `POST /outfits` racing an item deletion now returns `404`, not `500`: the requested items are locked `FOR KEY SHARE`.
- `GET /outfits` and `GET /outfits/{outfit_id}` read everything in one statement, so they always show one consistent state.
- Older rows with `NULL` columns are returned with defaults (`status` and `created_at` as `null`) instead of `500`. See [docs/api.md: Item fields](docs/api.md#item-fields).
- The test suite works with the Microsoft Store Python on Windows.

**Other limitations:**
- **Generation time:** grows with clean tops × bottoms × shoes. Very large wardrobes take seconds, and production runs one API worker on one vCPU with about 2 GB of RAM.
- **Recency:** has no effect, because `last_worn_at` is never set.
- **Scoring inputs:** OUTERWEAR is excluded from generation, and `warmth` and `waterproof` aren't scored.
- **Colors:** the name list is fixed; unknown colors score as neutral gray.
- **Warnings:** the test suite still produces deprecation warnings unrelated to scoring. Most come from `datetime.utcnow` used as column defaults in `backend/models.py`.
- **Laundry status in the app:** the backend supports cleanliness management (`POST /items/{item_id}/clean`, `POST /items/{item_id}/dirty`, `POST /items/laundry/reset`, and `GET /items?status=`), and outfit generation uses only clean items. The Android app doesn't yet have controls to mark items clean or dirty, so it can be exercised through the API (for example the interactive docs at `/docs`). See [docs/api.md](docs/api.md).
