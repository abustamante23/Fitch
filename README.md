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
| `COMPOSE_PROJECT_NAME` | Docker Compose project name, which prefixes volume names (`<project>_image_data`) | No | The directory name, lowercased (`fitch` for a `Fitch` clone) | Compose project name | CI and the [release rehearsal](#restoration-rehearsal) set a unique one per run; leave unset in production | Changing it in production points Compose at **new, empty volumes** |
| `REHEARSAL_DISPOSABLE_HOST` | Confirms `scripts/rehearsal/rehearse.py` runs on a throwaway Docker host | No | unset (the rehearsal refuses to run) | `yes` | `release-rehearsal.yml` only | **Never set it on the Droplet.** The rehearsal stops, restores and rolls back the deployment in `~/Fitch` and rewrites the user's crontab |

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

[docs/api.md: Requirements for the Android app](docs/api.md#requirements-for-the-android-app): base URL, bearer tokens, relative `image_uri` values loaded with the token, the item and photo upload flow, and [using outfit recommendations in the app](docs/api.md#outfit-recommendations-in-the-app). The app currently hard-codes `http://127.0.0.1:8000/`; switching it to `https://api.fitch.live` is FE-01 (#19).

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

A second workflow, `.github/workflows/release-rehearsal.yml`, rehearses the release, backup, restore and rollback procedures on a disposable runner, with the same isolation. See [Restoration rehearsal](#restoration-rehearsal).

## DigitalOcean deployment

### Production server

Verified on the existing Droplet over SSH, November 2026:

| Specification | Value |
| --- | --- |
| Operating system | Ubuntu 24.04.5 LTS (Noble Numbat) |
| CPU | 1 vCPU |
| Memory | about 2 GB (1.9 GiB reported) |
| Swap | **none configured** |
| Root filesystem | 48 GB |
| Docker Engine | 29.10.0 |
| Docker Compose | v5.8.0 |
| Firewall | DigitalOcean Cloud Firewall (Ubuntu UFW inactive) |

Utilization at the time of inspection (a snapshot, not a guarantee): 4 GB disk used (9%), 44 GB free, 1.4 GiB memory available.

**Resource limits to keep in mind:**
- **CPU:** one vCPU is shared by Caddy, the API (one worker) and PostgreSQL. Large outfit generations (seconds for very large wardrobes) or several concurrent users can saturate it.
- **Memory:** with no swap, Docker image builds and memory-heavy operations can exhaust memory. Check `free -h` first, and keep builds to one at a time.
- **Disk:** check `df -h /` before builds, backups and deployments. Backups are written to the same disk until they're moved off the Droplet.
- **Growth:** monitor the database and the image volume (`docker system df -v`).
- **Production performance and resource use haven't been measured yet**; that's part of #15.

Don't change the Droplet, swap or firewall as part of a release. Infrastructure changes are separate decisions.

### Firewall

The Droplet uses a **DigitalOcean Cloud Firewall**, not UFW. **These are the recommended inbound rules.** The rules actually configured haven't been independently verified, so compare them in the DigitalOcean control panel.

| Protocol | Port | Purpose | Sources |
| --- | --- | --- | --- |
| TCP | 22 | SSH | Trusted administrator IP addresses only |
| TCP | 80 | HTTP: Let's Encrypt validation and the redirect to HTTPS | Public |
| TCP | 443 | HTTPS | Public |
| UDP | 443 | HTTP/3 (optional) | Public |
| TCP | 8000 | FastAPI | **Never public**: bound to `127.0.0.1` and reached only through Caddy |
| TCP | 5432 | PostgreSQL | **Never public**: not published on the host at all |

### First deployment

For a new Ubuntu 24.04 Droplet. **The existing production server is already set up; to update it, use [Releasing an update](#releasing-an-update).**

> **Verification status:** these steps were written from the repository configuration (`compose.yaml`, `Dockerfile`, `Caddyfile`) and the verified server specifications. **They haven't been run on a new Droplet.** CI builds the image and runs the Compose stack without Caddy on every pull request.

1. **Droplet:** Ubuntu 24.04 LTS, at least the size above, and SSH key authentication.
2. **DNS:** an `A` record for `api.fitch.live` pointing to the Droplet's public IPv4 address (and `AAAA` for IPv6, if used). It must resolve before Caddy can get a certificate: check with `dig +short api.fitch.live`.
3. **Firewall:** attach a Cloud Firewall with the [rules above](#firewall).
4. **Docker:** install Docker Engine and the Compose plugin from Docker's official apt repository, following [docs.docker.com/engine/install/ubuntu](https://docs.docker.com/engine/install/ubuntu/). Then verify:
   ```bash
   docker --version && docker compose version
   sudo docker run --rm hello-world
   ```
5. **Code:** clone into a directory named `Fitch`, which makes the Compose project `fitch`, and check out the approved release commit:
   ```bash
   git clone https://github.com/abustamante23/Fitch.git && cd Fitch && git checkout --detach <approved-commit-sha>
   ```
6. **Secrets:** create `.env` with `POSTGRES_PASSWORD` and `JWT_SECRET_KEY`, generated as shown in [Run with Docker Compose](#run-with-docker-compose). Then `chmod 600 .env`. Never paste these values into tickets, chat or logs.
7. **Resource check:** `df -h /` and `free -h`.
8. **Build, migrate and start:**
   ```bash
   docker compose build
   docker compose run --rm api alembic upgrade head
   docker compose run --rm api alembic current        # ends with "(head)"
   docker compose up -d
   docker compose ps                                  # db and api "healthy", caddy running
   ```
   The volumes `postgres_data`, `image_data`, `caddy_data` and `caddy_config` are created automatically, and persist across restarts and rebuilds.
9. **Verify from outside the Droplet.** These are real `GET` requests that fail on HTTP errors and validate the certificate (never use `-k`):
   ```bash
   curl --fail --silent --show-error https://api.fitch.live/health | grep -Fxq '{"status":"ok"}' && echo "health: ok"
   curl --fail --silent --show-error --dump-header - --output /dev/null https://api.fitch.live/health   # status line and headers
   curl --silent --show-error --output /dev/null --write-out '%{http_code} -> %{redirect_url}
' http://api.fitch.live/health   # a 3xx redirect to https://
   ```
   Then register the smoke-test accounts and run the [production smoke test](#production-smoke-test).
10. **Exposure check:** from outside, ports 8000 and 5432 must not be reachable, e.g. `nc -zv -w3 <droplet-ip> 8000` should fail.

## Releasing an update

A repeatable procedure for updating the existing production deployment. **Only deploy a reviewed commit on `main` whose CI run passed.**

> **Verification status:** this procedure, the [backup and restore](#backup-and-restore) procedures and the rollback steps have been **rehearsed end to end on a disposable Docker host**, exactly as written in this README, by `release-rehearsal.yml` ([Restoration rehearsal](#restoration-rehearsal)). The first passing run was in November 2026, for #15 phase 2 ([run 46227559445](https://github.com/abustamante23/Fitch/actions/runs/46227559445)). It covered a normal release, a release with a migration that had to be rolled back with a restore, a failing migration, a standalone backup and restore, and five deliberate failures. That rehearsal also found and corrected a defect: the blocks used to pass their script on standard input (see [How the procedures are run](#how-the-procedures-are-run)).
>
> **Still unverified:** none of this has been run against production. Not rehearsed: Caddy, public HTTPS and certificates, an actual transfer off the Droplet, and the Droplet itself (its firewall, resources and performance). Those are #15 phase 3. The [production smoke test](#production-smoke-test) script has only been run against disposable servers, never against `https://api.fitch.live`.
>
> **Before every release, the rehearsal must have passed for the release commit.** It runs automatically on pull requests that change the backend, procedures or deployment files. Otherwise run it manually (see [Restoration rehearsal](#restoration-rehearsal)).

### How the procedures are run

All production procedures run on the Droplet, in the deployment checkout (the directory holding `compose.yaml` and the production `.env`, `~/Fitch` below). Each release or backup gets its own **release directory**, readable only by you, for its state, backups and notes:

<!-- rehearsal: procedures-setup -->
```bash
cd ~/Fitch && RELEASE_DIR=~/fitch-releases/$(date -u +%Y%m%dT%H%M%SZ) && export RELEASE_DIR   && mkdir -p "$RELEASE_DIR" && chmod 700 "$RELEASE_DIR" && echo "$RELEASE_DIR"
```

- **Fail-fast blocks:** multi-step blocks run as `bash -euo pipefail /dev/fd/3 < /dev/null 3<<'EOF' … EOF`. The script is handed to bash on file descriptor 3, and its commands get an empty standard input. **Don't shorten it to `bash <<'EOF'`:** then the script is bash's standard input, and `docker compose exec` or `docker compose run` inside it read the rest of the script as their own input, so the block silently stops part-way and still reports success (found by the [rehearsal](#restoration-rehearsal)). They stop at the first failing command, or print `STOP: …` and exit when a check fails. **If a block stops, don't continue with the next step:** follow [What to do when something fails](#what-to-do-when-something-fails).
- **Same shell:** keep the same shell open for the whole release, because the blocks need `RELEASE_DIR`. If you lose it, `export RELEASE_DIR=` with the same directory again.

### Release steps

| # | Step | API state |
| --- | --- | --- |
| 1 | [Verify the release commit and CI](#1-verify-the-release-commit-and-ci) | old version serving |
| 2 | [Identify the running deployment](#identify-the-running-deployment) and [keep its image for rollback](#2-keep-the-running-image-for-rollback) | old version serving |
| 3 | [Build the new image](#3-build-the-new-image) | old version serving |
| 4 | [Start maintenance: stop all writers](#stop-all-writers) | **offline** |
| 5 | [Coordinated backup](#coordinated-backup) and [verification](#verify-the-backup) | offline |
| 6 | [Apply migrations](#6-apply-migrations) | offline |
| 7 | [Verify the database revision and schema](#7-verify-the-database) | offline |
| 8 | [Start the new version](#8-start-the-new-version) | new version serving |
| 9 | [Health check and smoke test](#9-health-check-and-smoke-test) | new version serving |
| 10 | [End maintenance](#10-end-maintenance) | new version serving |

During maintenance (steps 4–8), Caddy keeps running and answers `502` for API requests.

#### 1. Verify the release commit and CI

On your own machine, note the full commit SHA of the approved release on `main`, and confirm its CI run passed:

```bash
gh run list --workflow backend-validation.yml --branch main --limit 10   # the release commit's run: "completed success"
```

Before continuing:
- confirm no release-blocking issues are open (#15 at the time of writing);
- read the release's notes for migrations and data changes;
- on the Droplet, check resources: `df -h /` (room for a build plus a backup) and `free -h` (there's no swap).

#### 2. Keep the running image for rollback

First run [Identify the running deployment](#identify-the-running-deployment), which writes `deployment.env`. Then tag the image **the running container actually uses**, and check the tag:

<!-- rehearsal: release-keep-image -->
```bash
bash -euo pipefail /dev/fd/3 < /dev/null 3<<'EOF'
fail() { echo "STOP: $*" >&2; exit 1; }
cd ~/Fitch
source "$RELEASE_DIR/deployment.env"
[ "$CONFIG_MATCHES_RUNNING" = yes ] || fail "the running api's configuration doesn't match this checkout: resolve it first (see Identify the running deployment)"
ROLLBACK_IMAGE="fitch-api-rollback:$(basename "$RELEASE_DIR")"
docker tag "$RUNNING_IMAGE_ID" "$ROLLBACK_IMAGE"
[ "$(docker image inspect --format '{{ .Id }}' "$ROLLBACK_IMAGE")" = "$RUNNING_IMAGE_ID" ] \
  || fail "the rollback tag $ROLLBACK_IMAGE doesn't point at the running image"
echo "ROLLBACK_IMAGE=$ROLLBACK_IMAGE" >> "$RELEASE_DIR/deployment.env"
echo "rollback image: $ROLLBACK_IMAGE -> $RUNNING_IMAGE_ID"
EOF
```

#### 3. Build the new image

Still before maintenance. The running container keeps its image while the new one builds. Set `RELEASE_COMMIT` to the full SHA from step 1:

<!-- rehearsal: release-build -->
```bash
export RELEASE_COMMIT=<full-approved-commit-sha>
bash -euo pipefail /dev/fd/3 < /dev/null 3<<'EOF'
fail() { echo "STOP: $*" >&2; exit 1; }
cd ~/Fitch
source "$RELEASE_DIR/deployment.env"
: "${RELEASE_COMMIT:?set RELEASE_COMMIT to the approved full commit SHA first}"
git fetch origin
git checkout --detach "$RELEASE_COMMIT"
[ "$(git rev-parse HEAD)" = "$RELEASE_COMMIT" ] || fail "checkout is not the approved commit"
docker compose build api
SERVICE_IMAGE=$(docker compose config --images | grep -- '-api$') || fail "cannot determine the api image name"
NEW_IMAGE_ID=$(docker image inspect --format '{{ .Id }}' "$SERVICE_IMAGE")
# Identical when the release doesn't change anything the image is built from (e.g. compose.yaml
# or Caddyfile only): that's allowed, and the rollback image is the same image.
[ "$NEW_IMAGE_ID" != "$RUNNING_IMAGE_ID" ] || echo "NOTE: the new build is identical to the running image (no application changes)" >&2
mkdir "$RELEASE_DIR/release-config"                  # the new release's configuration, kept apart from running-config/
cp compose.yaml Caddyfile "$RELEASE_DIR/release-config/"
{ echo "RELEASE_COMMIT=$RELEASE_COMMIT"; echo "SERVICE_IMAGE=$SERVICE_IMAGE"; echo "NEW_IMAGE_ID=$NEW_IMAGE_ID"; } >> "$RELEASE_DIR/deployment.env"
echo "built $SERVICE_IMAGE -> $NEW_IMAGE_ID"
EOF
```

<<<<<<< HEAD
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


=======
**If the build fails, nothing has changed:** the old version is still serving. Put the checkout back with `git checkout --detach <CHECKOUT_COMMIT from deployment.env>`, then investigate.

From here, `compose.yaml` and `Caddyfile` in the checkout belong to the **new** release. The running deployment's configuration is in `running-config/`, which is what the backup stores.

#### 4. Start maintenance

Follow [Stop all writers](#stop-all-writers). From here until step 8 the API stays offline. **Don't restart the old version while a migration may have changed the schema.**

#### 5. Back up

Run [Coordinated backup](#coordinated-backup), then [Verify the backup](#verify-the-backup). Copy it off the Droplet ([Store backups off the Droplet](#store-backups-off-the-droplet)) before continuing if the release contains migrations that change or delete data.

#### 6. Apply migrations

Migrations run with the **new** image, while the old API is stopped:

<!-- rehearsal: release-migrate -->
```bash
bash -euo pipefail /dev/fd/3 < /dev/null 3<<'EOF'
cd ~/Fitch
source "$RELEASE_DIR/deployment.env"
docker compose run --rm --no-deps api alembic upgrade head 2>&1 | tee "$RELEASE_DIR/migrate.log"
EOF
```

`alembic/env.py` runs all pending migrations in **one transaction**, so on PostgreSQL a failed upgrade normally rolls back completely. Don't rely on that: [check the revision](#7-verify-the-database) either way. A future migration may contain steps that can't run in a transaction.

#### 7. Verify the database

<!-- rehearsal: release-verify-db -->
```bash
bash -euo pipefail /dev/fd/3 < /dev/null 3<<'EOF'
fail() { echo "STOP: $*" >&2; exit 1; }
cd ~/Fitch
source "$RELEASE_DIR/deployment.env"
CURRENT=$(docker compose run --rm --no-deps api alembic current 2>/dev/null | tail -1)
HEADS=$(docker compose run --rm --no-deps api alembic heads 2>/dev/null | tail -1)
echo "before: $DB_REVISION   now: $CURRENT   release head: $HEADS"
case "$CURRENT" in *"(head)"*) ;; *) fail "the database is not at the release's head revision" ;; esac
docker compose run --rm --no-deps api alembic check || fail "the schema doesn't match the release's models"
EOF
```

#### 8. Start the new version

<!-- rehearsal: release-start -->
```bash
docker compose up -d --no-build --wait --wait-timeout 180 api && docker compose ps
```

`--no-build` uses the image built in step 3. `--wait` returns only once the health check passes, and fails otherwise. The `db` and `caddy` containers and all volumes are left as they are.

#### 9. Health check and smoke test

From your own machine, against the public URL, with certificate validation (never `-k`):

<!-- rehearsal: release-health -->
```bash
curl --fail --silent --show-error https://api.fitch.live/health | grep -Fxq '{"status":"ok"}' && echo "health: ok"
curl --fail --silent --show-error --dump-header - --output /dev/null https://api.fitch.live/health   # status line and headers
```

Then run the [production smoke test](#production-smoke-test). **Any failure here is a failed release.**

#### 10. End maintenance

Restore the cron entries that [Stop all writers](#stop-all-writers) paused (saved in `$RELEASE_DIR/crontab.before`), and record the release. The image doesn't carry its commit, so `deployments.log` is the record of what's deployed:

<!-- rehearsal: release-end-maintenance -->
```bash
crontab "$RELEASE_DIR/crontab.before"
echo "$(date -u +%FT%TZ) commit=$(git rev-parse HEAD) image=$(docker inspect --format '{{ .Image }}' "$(docker compose ps --quiet api)")" >> ~/fitch-releases/deployments.log
```

Keep the release directory, including the backup, until the next successful release.

### What to do when something fails

| Failed during | State | What to do |
| --- | --- | --- |
| Steps 1–3 (before maintenance) | Nothing changed; the old version is serving | Put the checkout back (`git checkout --detach $CHECKOUT_COMMIT`), investigate, start again later |
| Step 4 or 5 (stopping writers, backup) | API stopped; **database not migrated** | Fix the problem and retry the backup, or abandon the release: `git checkout --detach $CHECKOUT_COMMIT`, `docker compose start api` (restarts the old, stopped container and its old image), restore the cron entries, then run the health check and smoke test |
| Step 6 or 7 (migrations) | API stopped; database state **uncertain** | **Keep the API offline.** Collect evidence: the error and whether the transaction rolled back (`$RELEASE_DIR/migrate.log`); `alembic current` compared with `DB_REVISION`; table sizes compared with the backup (see below). **An unchanged revision is supporting evidence, not proof** that nothing changed. **Fix forward** only if every migration was applied and step 7 passes. Otherwise run [Roll back the application](#roll-back-the-application): it starts the previous version **only if** the revision is unchanged **and** the previous image's own checks pass against the current database (schema check, image references). **If any check fails, or the evidence is unclear, keep the API offline, [restore the backup](#restore) (failed-release rollback) and then roll back the application.** Never start the old version on a schema it doesn't match |
| Step 8 or 9 (new version unhealthy, smoke test failed) | New version may be running | Stop it: `docker compose stop api`. **No migration in this release** (revision unchanged): [roll back the application](#roll-back-the-application); its checks decide whether the previous version may start. **The release migrated:** read that migration's notes. Unless they explicitly say the old version works with the new schema, [restore the backup](#restore) first, then roll back the application |
| Out of memory or disk at any point | Depends on the step | Stop, free resources, then use the row for that step |

A matching Alembic revision only says which migrations ran, not that every data change was reversible. If any step reports something unexpected, stay offline and restore the backup.

**Table sizes after a failed migration**, compared with the backup taken in step 5 (nothing may have written since: the API is still stopped):

<!-- rehearsal: failed-migration-table-sizes -->
```bash
bash -euo pipefail /dev/fd/3 < /dev/null 3<<'EOF'
cd ~/Fitch
NOW=$(docker compose exec -T db psql -U fitch -d fitch -Atc "SELECT 'count_users=' || count(*) FROM users
  UNION ALL SELECT 'count_clothing_items=' || count(*) FROM clothing_items
  UNION ALL SELECT 'count_outfits=' || count(*) FROM outfits UNION ALL SELECT 'count_outfit_items=' || count(*) FROM outfit_items")
if [ "$NOW" = "$(grep '^count_' "$RELEASE_DIR/backup/MANIFEST")" ]; then echo "table sizes unchanged"; else echo "STOP: table sizes differ from the backup: restore it" >&2; exit 1; fi
EOF
```

Unchanged sizes are, again, only evidence. The rollback's schema check and image-reference check must also pass.

### Roll back the application

Switches the API back to the image recorded in step 2, using the configuration it ran with. **If a [restore](#restore) is needed, it must have completed and passed its checks first.** The block verifies everything **with the rollback image itself** and starts the API only if every check passes. If it stops, the API stays offline.

<!-- rehearsal: rollback -->
```bash
bash -euo pipefail /dev/fd/3 < /dev/null 3<<'EOF'
fail() { echo "STOP: $*" >&2; exit 1; }
cd ~/Fitch
source "$RELEASE_DIR/deployment.env"
[ -n "${ROLLBACK_IMAGE:-}" ] || fail "no rollback image recorded"
[ "$(docker image inspect --format '{{ .Id }}' "$ROLLBACK_IMAGE")" = "$RUNNING_IMAGE_ID" ] || fail "rollback image missing or changed"
docker compose stop api
# 1. The configuration the previous version ran with
git checkout --detach "$CHECKOUT_COMMIT"
[ "$(docker compose config --hash api | awk '{ print $2 }')" = "$RUNNING_CONFIG_HASH" ] \
  || fail "this checkout's compose configuration isn't the one the previous version ran with: compare with $RELEASE_DIR/running-config/"
# 2. The previous image, under the name Compose uses for the api service
SERVICE_IMAGE=$(docker compose config --images | grep -- '-api$') || fail "cannot determine the api image name"
docker tag "$ROLLBACK_IMAGE" "$SERVICE_IMAGE"
[ "$(docker image inspect --format '{{ .Id }}' "$SERVICE_IMAGE")" = "$RUNNING_IMAGE_ID" ] || fail "retag failed"
# 3. The database must be at the revision the previous version ran with...
CURRENT=$(docker compose exec -T db psql -U fitch -d fitch -Atc 'SELECT version_num FROM alembic_version')
[ "$CURRENT" = "$DB_REVISION" ] || fail "database is at $CURRENT, the previous version expects $DB_REVISION: restore first"
# 4. ...and pass the previous image's own checks (these run the rollback image, which is now tagged)
docker compose run --rm --no-deps api alembic current | grep '(head)' > /dev/null || fail "the database isn't at the previous version's head revision"
docker compose run --rm --no-deps api alembic check || fail "the schema doesn't match the previous version's models: restore the backup"
docker compose run --rm --no-deps api python -m backend.image_cleanup || fail "image references and files don't match: investigate or restore"
# 5. Only now start it
docker compose up -d --no-build --wait --wait-timeout 180 api
EOF
```

Then run the [health check and smoke test](#9-health-check-and-smoke-test), and restore the cron entries.

### Production smoke test

`scripts/smoke_test.py` checks a deployed API end to end. It uses only the Python standard library.
- **Pass/fail:** every check asserts the exact HTTP status and the returned data, and the script exits non-zero on the first mismatch.
- **What it covers:** health; authentication with and without a token; the identity of both accounts; item creation, update and read-back; the clean-item list; image upload, plus download by the owner (`200`), without a token (`401`) and by the other user (`404`); generation returning exactly the created outfit; saving and reading the outfit; cross-user `404`s; and deletion integrity (the outfit keeps its remaining items, the image is removed, and the outfit is removed with its last item).
- **Data:** it creates and deletes only its own data. Item and outfit names start with `smoke-test`. Cleanup runs even after a failure: each deletion is attempted separately, and a failed one (including a dropped connection) is reported after the original failure, without stopping the rest. Any cleanup problem means no `PASS`.
- **Exit codes:** `0` passed, `1` a check failed, `2` configuration or connection error.
- **TLS:** certificates are always verified.

**One-time setup: two dedicated smoke-test accounts.** Never use real users' accounts. Use two addresses you control, and store the passwords in a password manager.

```bash
python3 scripts/smoke_test.py --register     # prompts for both emails and passwords; passwords aren't echoed
```

`--register` against production creates those two accounts there. That's a one-time, deliberate action.

**After each deployment**, from your machine in a checkout of the repository:

```bash
python3 scripts/smoke_test.py                 # prompts, or reads FITCH_SMOKE_EMAIL(_2) / FITCH_SMOKE_PASSWORD(_2)
```

To avoid retyping, set the variables for one shell session only. `read -rs` doesn't echo and doesn't enter your shell history:

```bash
read -r FITCH_SMOKE_EMAIL; read -rs FITCH_SMOKE_PASSWORD; read -r FITCH_SMOKE_EMAIL_2; read -rs FITCH_SMOKE_PASSWORD_2
export FITCH_SMOKE_EMAIL FITCH_SMOKE_PASSWORD FITCH_SMOKE_EMAIL_2 FITCH_SMOKE_PASSWORD_2
```

Other ways to run it:
- **Disposable server:** use `--base-url`, e.g. `--base-url http://127.0.0.1:8000`. That's how it's tested.
- **Automated tests:** `tests/test_smoke_script.py` runs it against a local server, including deliberately wrong expectations, which must make it fail.

**Image persistence:** this check isn't covered by the script. After `docker compose restart api`, download an image that existed before the restart.

## Backup and restore

The database holds the image keys and the `image_data` volume holds the files, so **a backup is only consistent if nothing writes to either while both are taken.** Back them up together, as one set, with all writers stopped, and restore them as one set. Matching checksums only show that files weren't corrupted or altered after the backup. They **don't** show that the database and images match: [Verify the backup](#verify-the-backup) checks that separately.

> **Verification status:** these procedures have been rehearsed end to end on a disposable Docker host by `release-rehearsal.yml`, including deliberate failures, but **not run against production**. See [Releasing an update](#releasing-an-update) for what has and hasn't been verified, and [Restoration rehearsal](#restoration-rehearsal) for the rehearsal.

Every backup contains personal data (emails, password hashes, photos) and the production secrets (`.env`). Keep it access-restricted and encrypted at rest.

### Identify the running deployment

Never assume names: read them from the running containers. This writes `$RELEASE_DIR/deployment.env`, which the other procedures use, and stops if anything doesn't match.

<!-- rehearsal: identify -->
```bash
bash -euo pipefail /dev/fd/3 < /dev/null 3<<'EOF'
fail() { echo "STOP: $*" >&2; exit 1; }
cd ~/Fitch
API=$(docker compose ps --all --quiet api)
[ -n "$API" ] || fail "no api container for this Compose project: are you in the deployment directory?"
[ "$(printf '%s\n' "$API" | wc -l)" -eq 1 ] || fail "more than one api container"
DB=$(docker compose ps --quiet db)
[ -n "$DB" ] || fail "the db container isn't running"
PROJECT=$(docker inspect --format '{{ index .Config.Labels "com.docker.compose.project" }}' "$API")
COMPOSE_NAME=$(docker compose config --format json | python3 -c 'import json, sys; print(json.load(sys.stdin)["name"])')
[ "$PROJECT" = "$COMPOSE_NAME" ] || fail "running project '$PROJECT' differs from this directory's project '$COMPOSE_NAME'"
RUNNING_IMAGE_ID=$(docker inspect --format '{{ .Image }}' "$API")
RUNNING_IMAGE_REF=$(docker inspect --format '{{ .Config.Image }}' "$API")
IMAGE_VOLUME=$(docker inspect --format '{{ range .Mounts }}{{ if eq .Destination "/data/images" }}{{ .Name }}{{ end }}{{ end }}' "$API")
DB_VOLUME=$(docker inspect --format '{{ range .Mounts }}{{ if eq .Destination "/var/lib/postgresql/data" }}{{ .Name }}{{ end }}{{ end }}' "$DB")
[ -n "$IMAGE_VOLUME" ] || fail "no volume is mounted at /data/images in the api container"
[ -n "$DB_VOLUME" ] || fail "no volume is mounted at /var/lib/postgresql/data in the db container"
for VOLUME in "$IMAGE_VOLUME" "$DB_VOLUME"; do
  OWNER=$(docker volume inspect --format '{{ index .Labels "com.docker.compose.project" }}' "$VOLUME") \
    || fail "volume $VOLUME doesn't exist"
  [ "$OWNER" = "$PROJECT" ] || fail "volume $VOLUME belongs to project '$OWNER', not '$PROJECT'"
done
DB_REVISION=$(docker compose exec -T db psql -U fitch -d fitch -Atc 'SELECT version_num FROM alembic_version')
[ -n "$DB_REVISION" ] || fail "cannot read the database revision"
# The running configuration, captured before anything is checked out (compose.yaml and the
# bind-mounted Caddyfile), and whether this checkout's compose configuration is the one the
# running api container was created from (Compose's config hash).
git diff --quiet HEAD -- compose.yaml Caddyfile || fail "compose.yaml or Caddyfile has uncommitted local changes: record and resolve them first"
mkdir -p "$RELEASE_DIR/running-config"
cp compose.yaml Caddyfile "$RELEASE_DIR/running-config/"
RUNNING_CONFIG_HASH=$(docker inspect --format '{{ index .Config.Labels "com.docker.compose.config-hash" }}' "$API")
CHECKOUT_CONFIG_HASH=$(docker compose config --hash api | awk '{ print $2 }')
if [ -n "$RUNNING_CONFIG_HASH" ] && [ "$RUNNING_CONFIG_HASH" = "$CHECKOUT_CONFIG_HASH" ]; then CONFIG_MATCHES_RUNNING=yes; else CONFIG_MATCHES_RUNNING=no; fi
cat > "$RELEASE_DIR/deployment.env" <<STATE
PROJECT=$PROJECT
RUNNING_IMAGE_ID=$RUNNING_IMAGE_ID
RUNNING_IMAGE_REF=$RUNNING_IMAGE_REF
IMAGE_CREATED=$(docker image inspect --format '{{ .Created }}' "$RUNNING_IMAGE_ID")
IMAGE_VOLUME=$IMAGE_VOLUME
DB_VOLUME=$DB_VOLUME
DB_REVISION=$DB_REVISION
CHECKOUT_COMMIT=$(git rev-parse HEAD)
RUNNING_CONFIG_HASH=$RUNNING_CONFIG_HASH
CONFIG_MATCHES_RUNNING=$CONFIG_MATCHES_RUNNING
STATE
chmod 600 "$RELEASE_DIR/deployment.env"
cat "$RELEASE_DIR/deployment.env"
[ "$CONFIG_MATCHES_RUNNING" = yes ] || echo "WARNING: this checkout's compose configuration is not the one the running api was created from (see below)" >&2
EOF
```

- **Checkout vs running deployment:** `CHECKOUT_COMMIT` is what the deployment directory has checked out, which isn't necessarily what's running. The running image's ID is the reliable identity. The commit that image was built from is recorded in `~/fitch-releases/deployments.log` (step 10 of a release); if the log has no entry yet, compare `IMAGE_CREATED` with the release history.
- **Running configuration:** `running-config/` keeps the `compose.yaml` and `Caddyfile` captured **before anything is checked out**. They belong with the running image and the backup. `CONFIG_MATCHES_RUNNING=yes` means this checkout's compose configuration is exactly the one the running `api` container was created from: Compose's config hash covers the service definition and the `.env` values it uses. **If it's `no`, the configuration behind the running deployment is uncertain.** Find and restore the configuration it was created from before relying on it for rollback, and don't release until it's resolved: [step 2](#2-keep-the-running-image-for-rollback) stops on it. The `Caddyfile` is bind-mounted, so Caddy uses the copy on disk as it was when Caddy last started.

### Stop all writers

The API is the only process that writes to the database and the image files, apart from the [image cleanup command](#cleanup-command) if it's scheduled.

<!-- rehearsal: stop-writers-pause -->
```bash
crontab -l > "$RELEASE_DIR/crontab.before" 2>/dev/null || : > "$RELEASE_DIR/crontab.before"
grep -v 'backend.image_cleanup' "$RELEASE_DIR/crontab.before" | crontab -     # pause scheduled cleanup
docker compose stop api
```

Then check that nothing can write any more:

<!-- rehearsal: stop-writers-check -->
```bash
bash -euo pipefail /dev/fd/3 < /dev/null 3<<'EOF'
fail() { echo "STOP: $*" >&2; exit 1; }
cd ~/Fitch
source "$RELEASE_DIR/deployment.env"
RUNNING=$(docker ps --quiet --filter "label=com.docker.compose.project=$PROJECT" --filter "label=com.docker.compose.service=api")
[ -z "$RUNNING" ] || fail "api containers (including one-off 'docker compose run' containers) are still running"
if pgrep -f backend.image_cleanup > /dev/null; then fail "an image cleanup process is running"; fi
SESSIONS=$(docker compose exec -T db psql -U fitch -d fitch -Atc \
  "SELECT count(*) FROM pg_stat_activity WHERE datname = 'fitch' AND pid <> pg_backend_pid()")
[ "$SESSIONS" = 0 ] || fail "$SESSIONS other database sessions are still open"
echo "all writers stopped"
EOF
```

PostgreSQL itself keeps running: the backup needs it. **Writers stay stopped until the backup has been created and verified.**

**When to resume:**
- **Standalone backup:** after [verification](#verify-the-backup) passes, restart the stopped API container and restore the cron entries, then run the [health check](#9-health-check-and-smoke-test):

  <!-- rehearsal: backup-resume -->
  ```bash
  docker compose start api
  crontab "$RELEASE_DIR/crontab.before"
  ```
- **Release:** resume only at [step 8](#8-start-the-new-version) of the release.

### Coordinated backup

The one backup procedure, used both on its own and in step 5 of a release. Requirements:
- `deployment.env` exists ([Identify the running deployment](#identify-the-running-deployment));
- **[all writers are stopped](#stop-all-writers).**

<!-- rehearsal: coordinated-backup -->
```bash
bash -euo pipefail /dev/fd/3 < /dev/null 3<<'EOF'
fail() { echo "STOP: $*" >&2; exit 1; }
cd ~/Fitch
source "$RELEASE_DIR/deployment.env"
[ -z "$(docker ps --quiet --filter "label=com.docker.compose.project=$PROJECT" --filter "label=com.docker.compose.service=api")" ] \
  || fail "the API is running: stop all writers first"
umask 077
B="$RELEASE_DIR/backup"
mkdir "$B"                                           # fails rather than overwrite an existing backup
STARTED=$(date -u +%FT%TZ)
docker compose exec -T db pg_dump -U fitch -d fitch --format=custom > "$B/db.dump"
[ -s "$B/db.dump" ] || fail "the database dump is empty"
docker run --rm -v "$IMAGE_VOLUME:/data:ro" -v "$B:/backup" --entrypoint sh postgres:16 -euc \
  "tar --numeric-owner -czpf /backup/images.tar.gz -C /data . && chown $(id -u):$(id -g) /backup/images.tar.gz && chmod 600 /backup/images.tar.gz"
cp .env "$B/env"                                     # the production secrets needed to recover the deployment
[ -f "$RELEASE_DIR/running-config/compose.yaml" ] || fail "no running-config/: run Identify the running deployment first"
cp "$RELEASE_DIR/running-config/compose.yaml" "$RELEASE_DIR/running-config/Caddyfile" "$B/"   # the running deployment's configuration, not the checkout's
COUNTS=$(docker compose exec -T db psql -U fitch -d fitch -Atc "SELECT 'count_users=' || count(*) FROM users
  UNION ALL SELECT 'count_clothing_items=' || count(*) FROM clothing_items
  UNION ALL SELECT 'count_outfits=' || count(*) FROM outfits UNION ALL SELECT 'count_outfit_items=' || count(*) FROM outfit_items")
cat > "$B/MANIFEST" <<MANIFEST
started_utc=$STARTED
finished_utc=$(date -u +%FT%TZ)
project=$PROJECT
image_volume=$IMAGE_VOLUME
db_volume=$DB_VOLUME
running_image_id=$RUNNING_IMAGE_ID
db_revision=$DB_REVISION
checkout_commit_at_identification=$CHECKOUT_COMMIT
running_config_hash=$RUNNING_CONFIG_HASH
config_matches_running=$CONFIG_MATCHES_RUNNING
$COUNTS
MANIFEST
(cd "$B" && sha256sum db.dump images.tar.gz env compose.yaml Caddyfile MANIFEST > SHA256SUMS)
chmod 600 "$B"/*
ls -l "$B"
EOF
```

- The `postgres:16` image is already on the Droplet. It's used here for GNU `tar`, which keeps numeric owners and permissions: image files are owned by uid `10001` with mode `0640`, and the directory has mode `0750`.
- `compose.yaml` and `Caddyfile` in the set are the **running** deployment's, copied from `running-config/`. During a release, the checkout already holds the new release's files.
- The `count_*` lines record table sizes at backup time, as evidence for [failed-migration checks](#what-to-do-when-something-fails).
- `env` is the production `.env`. It's the most sensitive file in the set. Alternatively, keep `POSTGRES_PASSWORD` and `JWT_SECRET_KEY` in a password manager and delete `env` from off-Droplet copies, **but then restoring requires those values.**

### Verify the backup

Checks the files are intact and readable, and that the database and image archive are consistent: **every image the database references is in the archive.** Run it while writers are still stopped, so the live database still equals the dump.

<!-- rehearsal: verify-backup -->
```bash
bash -euo pipefail /dev/fd/3 < /dev/null 3<<'EOF'
fail() { echo "STOP: $*" >&2; exit 1; }
cd ~/Fitch
source "$RELEASE_DIR/deployment.env"
B="$RELEASE_DIR/backup"
(cd "$B" && sha256sum --check --strict SHA256SUMS)
docker compose exec -T db pg_restore --list < "$B/db.dump" > "$B/db.toc" || fail "the database dump isn't readable"
docker run --rm -v "$B:/backup:ro" --entrypoint tar postgres:16 -tzf /backup/images.tar.gz \
  | sed -e 's#^\./##' -e '/^$/d' | sort > "$B/images.list" || fail "the image archive isn't readable"
docker compose exec -T db psql -U fitch -d fitch -Atc \
  "SELECT image_key FROM clothing_items WHERE image_key IS NOT NULL ORDER BY 1" > "$B/referenced-keys"
MISSING=$(grep -vxF -f "$B/images.list" "$B/referenced-keys" || true)
[ -z "$MISSING" ] || fail "$(printf '%s\n' "$MISSING" | wc -l) referenced image(s) are missing from the archive"
echo "backup verified: $(wc -l < "$B/referenced-keys") referenced images, $(wc -l < "$B/images.list") archive entries"
EOF
```

Archive entries that nothing references (orphans) are harmless; the [cleanup command](#cleanup-command) reports them.

### Store backups off the Droplet

A backup on the Droplet's own disk doesn't survive losing the Droplet. From your own machine:

<!-- rehearsal: offsite-copy -->
```bash
scp -r <user>@<droplet>:fitch-releases/<RELEASE>/backup ./fitch-backup-<RELEASE>
(cd ./fitch-backup-<RELEASE> && sha256sum --check --strict SHA256SUMS)
```

- Keep the copy on encrypted, access-restricted storage. It contains the production `.env` unless you removed it.
- Delete old backups according to a retention plan.
- DigitalOcean Droplet backups are an additional safeguard, not a replacement, because they aren't coordinated with the API.

### Restore

Restores the database and the images **from one backup set** into the running deployment. It's used in two situations, which differ only at the end:
- **Standalone restore:** steps 1–7. The application version checked in step 6 and started in step 7 is the one recorded as running (`RUNNING_IMAGE_ID`).
- **Failed-release rollback:** steps 1–5 only, then [Roll back the application](#roll-back-the-application). **Don't run steps 6–7.** The rollback checks the restored data **with the rollback image** and only then starts it.
  - Run steps 1–5 in a **new** release directory, which holds this restore's recovery backup. Set `RESTORE_FROM` to the failed release's backup (`<failed release directory>/backup`).
  - After step 5, switch back with `export RELEASE_DIR=<failed release directory>`, so the rollback uses that release's recorded rollback image, revision and configuration.
  - The database may still hold the release's migrated schema until step 3 has succeeded, so nothing may start before that.

**No step starts the API automatically**, and a partial restore must never be followed by starting it. Destructive, so:
- **Rehearse it first:** [Restoration rehearsal](#restoration-rehearsal) is required before relying on this in production.
- **Keep the API and all writers stopped** from start to finish. **If any step fails, stop and don't start the API.**

**1. Prepare.** Start a new release directory ([How the procedures are run](#how-the-procedures-are-run)), [identify the deployment](#identify-the-running-deployment) (it works with the API stopped) and [stop all writers](#stop-all-writers). Then set `RESTORE_FROM` to the backup set's directory on the Droplet, copying it back first if needed, and check it:

<!-- rehearsal: restore-prepare -->
```bash
export RESTORE_FROM=~/fitch-releases/<RELEASE>/backup      # the backup set to restore
bash -euo pipefail /dev/fd/3 < /dev/null 3<<'EOF'
fail() { echo "STOP: $*" >&2; exit 1; }
cd ~/Fitch
source "$RELEASE_DIR/deployment.env"
(cd "$RESTORE_FROM" && sha256sum --check --strict SHA256SUMS)          # db.dump and images.tar.gz from the same set
grep -qx "project=$PROJECT" "$RESTORE_FROM/MANIFEST" || fail "the backup is from another Compose project"
grep -qx "image_volume=$IMAGE_VOLUME" "$RESTORE_FROM/MANIFEST" || fail "the backup's image volume differs"
grep -qx "db_volume=$DB_VOLUME" "$RESTORE_FROM/MANIFEST" || fail "the backup's database volume differs from this deployment's"
cat "$RESTORE_FROM/MANIFEST"
EOF
```

**2. Keep the current state as a recovery point.** Run [Coordinated backup](#coordinated-backup) and [Verify the backup](#verify-the-backup) into the new release directory, so the restore itself can be undone. If the current database can't be dumped, note that, and continue only if you accept there's no way back.

**3. Restore the database**, all or nothing:

<!-- rehearsal: restore-db -->
```bash
bash -euo pipefail /dev/fd/3 < /dev/null 3<<'EOF'
fail() { echo "STOP: $*" >&2; exit 1; }
cd ~/Fitch
docker compose exec -T db pg_restore --clean --if-exists --single-transaction --exit-on-error \
  -U fitch -d fitch < "$RESTORE_FROM/db.dump"
RESTORED=$(docker compose exec -T db psql -U fitch -d fitch -Atc 'SELECT version_num FROM alembic_version')
EXPECTED=$(sed -n 's/^db_revision=//p' "$RESTORE_FROM/MANIFEST")
[ -n "$EXPECTED" ] && [ "$RESTORED" = "$EXPECTED" ] || fail "restored revision '$RESTORED' doesn't match the backup's '$EXPECTED'"
echo "database restored at revision $RESTORED"
EOF
```

`--single-transaction` with `--exit-on-error` either restores everything or nothing: on any error the database stays as it was.

**4. Stage and check the images**, without touching the live volume:

<!-- rehearsal: restore-stage-images -->
```bash
bash -euo pipefail /dev/fd/3 < /dev/null 3<<'EOF'
fail() { echo "STOP: $*" >&2; exit 1; }
cd ~/Fitch
source "$RELEASE_DIR/deployment.env"
STAGE="${PROJECT}_image_restore_$(basename "$RELEASE_DIR")"
docker volume create "$STAGE" > /dev/null
echo "STAGE=$STAGE" >> "$RELEASE_DIR/deployment.env"
docker run --rm -v "$STAGE:/stage" -v "$RESTORE_FROM:/backup:ro" --entrypoint tar postgres:16 \
  --numeric-owner -xzpf /backup/images.tar.gz -C /stage
docker run --rm -v "$STAGE:/stage:ro" --entrypoint sh postgres:16 -c 'cd /stage && ls -A' | sort > "$RELEASE_DIR/staged.list"
docker compose exec -T db psql -U fitch -d fitch -Atc \
  "SELECT image_key FROM clothing_items WHERE image_key IS NOT NULL ORDER BY 1" > "$RELEASE_DIR/restored-keys"
MISSING=$(grep -vxF -f "$RELEASE_DIR/staged.list" "$RELEASE_DIR/restored-keys" || true)
[ -z "$MISSING" ] || fail "staged images don't cover the restored database"
echo "staged: $(wc -l < "$RELEASE_DIR/staged.list") files for $(wc -l < "$RELEASE_DIR/restored-keys") referenced images"
EOF
```

**5. Replace the live images** with the checked staging copy, then confirm both are identical:

<!-- rehearsal: restore-replace-images -->
```bash
bash -euo pipefail /dev/fd/3 < /dev/null 3<<'EOF'
fail() { echo "STOP: $*" >&2; exit 1; }
cd ~/Fitch
source "$RELEASE_DIR/deployment.env"
docker run --rm -v "$STAGE:/stage:ro" -v "$IMAGE_VOLUME:/data" --entrypoint sh postgres:16 -euc \
  'find /data -mindepth 1 -delete && cp -a /stage/. /data/ && chown 10001 /data && chmod 750 /data'
SUMS='cd "$0" && find . -type f -exec sha256sum {} + | sort'
LIVE=$(docker run --rm -v "$IMAGE_VOLUME:/data:ro" --entrypoint sh postgres:16 -c "$SUMS" /data)
STAGED=$(docker run --rm -v "$STAGE:/stage:ro" --entrypoint sh postgres:16 -c "$SUMS" /stage)
[ "$LIVE" = "$STAGED" ] || fail "the live image volume doesn't match the staged copy"
docker volume rm "$STAGE" > /dev/null
echo "images restored: $(printf '%s\n' "$LIVE" | grep -c . || true) files"
EOF
```

File ownership and modes come from the archive (`--numeric-owner`, `-p`, `cp -a`): files are uid `10001`, mode `0640`; the directory is uid `10001`, mode `0750`.

**6. Standalone restore only: check compatibility with the intended version.** The intended version is the image recorded as running in this restore's `deployment.env`, explicitly tagged for the `api` service, not whichever image happens to carry that name. (Failed-release rollback: skip to [Roll back the application](#roll-back-the-application).)

<!-- rehearsal: restore-check-standalone -->
```bash
bash -euo pipefail /dev/fd/3 < /dev/null 3<<'EOF'
fail() { echo "STOP: $*" >&2; exit 1; }
cd ~/Fitch
source "$RELEASE_DIR/deployment.env"
[ "$CONFIG_MATCHES_RUNNING" = yes ] || fail "this checkout's configuration isn't the one the recorded version ran with"
SERVICE_IMAGE=$(docker compose config --images | grep -- '-api$') || fail "cannot determine the api image name"
docker tag "$RUNNING_IMAGE_ID" "$SERVICE_IMAGE"
[ "$(docker image inspect --format '{{ .Id }}' "$SERVICE_IMAGE")" = "$RUNNING_IMAGE_ID" ] || fail "retag failed"
docker compose run --rm --no-deps api alembic current | grep '(head)' > /dev/null || fail "the restored database isn't at this version's head revision"
docker compose run --rm --no-deps api alembic check || fail "the restored schema doesn't match this version's models"
docker compose run --rm --no-deps api python -m backend.image_cleanup || fail "image references and files don't match"
echo "restored data is compatible with $RUNNING_IMAGE_ID"
EOF
```

If it stops because the backup is from a different version, keep the API offline. Then either restore a backup that matches this version, or switch to the version that matches the backup ([Roll back the application](#roll-back-the-application), when you have its `deployment.env`).

**7. Standalone restore only, and only if step 6 passed:** start the API, then run the [health check and smoke test](#9-health-check-and-smoke-test), then restore the cron entries (`crontab "$RELEASE_DIR/crontab.before"`):

<!-- rehearsal: restore-start -->
```bash
docker compose up -d --no-build --wait --wait-timeout 180 api
```

**If only part of a restore succeeds:**

| Situation | Meaning | What to do |
| --- | --- | --- |
| Step 3 failed | Database as it was before the restore attempt (transaction rolled back); images untouched | **Keep the API offline:** that earlier state may be exactly what made the restore necessary, such as a migrated schema after a failed release. Investigate and retry step 3. Never start the API to get out of this |
| Step 3 succeeded, step 4 or 5 failed | **Database restored, images not (or partly)** | Keep the API offline. Retry steps 4–5 from the same backup set. If the archive itself is unusable, restore the step 2 recovery backup instead (database and images), which returns everything to the state before the restore |
| Step 5 verification failed | Live images don't match the staged copy | Keep offline. Re-run step 5; if it keeps failing, check disk space (`df -h /`) and restore from the recovery backup |
| Step 6 checks failed | Data restored, but this version doesn't match it | Keep offline. Use the application version that matches the backup ([roll back](#roll-back-the-application)) or migrate forward, then re-check |
| Any step failed | Partial restore | **The API is never started.** Start it only after steps 3–5 **and** the compatibility checks (step 6, or the checks in Roll back the application) have all passed |

### Restoration rehearsal

**Required before relying on the release, backup or restore procedures in production.** `.github/workflows/release-rehearsal.yml` runs these README procedures end to end on a **disposable GitHub-hosted runner**, never on the Droplet:
- on every pull request to `main` that changes the backend, migrations, Compose or Docker files, dependencies, `scripts/`, this README or `docs/api.md`;
- manually, with `gh workflow run release-rehearsal.yml -f baseline_ref=<deployed commit> -f release_ref=<candidate>`. The workflow file must be on `main` for manual runs. **The two references must have the same Alembic head:** the ordinary release stage rehearses a release without migrations (migrations are rehearsed with the synthetic versions below). The baseline must also contain #15 phase 1, and the release must descend from it. Other selections are rejected before anything is deployed.

A run must pass for the release commit before that commit is released. Results are in the run's job summary, and in a sanitized artifact (`release-rehearsal-<run>`): procedure logs, backup manifests, negative-test results and performance figures. It never contains `.env` files, dumps, backups, password hashes or tokens.

**What it runs**, with `scripts/rehearsal/rehearse.py`:

| Stage | Versions | Checked |
| --- | --- | --- |
| Deploy the baseline | N (pull requests: the PR's base commit) | Build, migrate, start `db` and `api`. Persistent fixtures: two users, items in every category, `CLEAN`/`DIRTY` and legacy `NULL` values, six images, three saved outfits with a non-sorted item order |
| Persistence | N | Restart, removal without volumes, and recreation of `db` and `api`. After each: the full database and image volume, and the fixtures' API responses, identical |
| Normal release | N → N+1 (pull requests: the PR's test merge commit) | Every release step, the off-Droplet copy, the running image and configuration hash, the cron pause and restore, `deployments.log`; then `scripts/rehearsal/e2e_check.py`, the smoke test and the [API walkthrough](docs/api.md#end-to-end-walkthrough) |
| Schema-changing release | N+1 → N+2: a real synthetic migration adding `clothing_items.season`, with the model change | The release succeeds, is then treated as failed: [rollback](#roll-back-the-application) without restore **must be refused** ("restore first"). Then the failed-release recovery: restore steps 1–5 in a new release directory, rollback, health and smoke test, data identical to before the release |
| Failing migration | N+1 → N+2-broken: adds a column and updates every item's notes, then raises | The upgrade fails for that reason; revision, schema, notes, table sizes and images unchanged; rollback **without** restore starts N+1 |
| Standalone backup and restore | N+1 | Backup, verification, resume; fixtures deliberately changed; restore steps 1–7; data identical to the backup |
| Negative tests | N+1 | A: a backup copy with a changed archive must fail restore step 1's checksums. B: a truncated `db.dump` with a deliberately updated checksum list must pass step 1 and `pg_restore --list`, then fail restore step 3 **after** the restore has started changing the database, and leave it unchanged. C: an image file missing from the volume must fail backup verification |
| Performance | N+1 | `GET /items/outfits` for 150 to 100,000 combinations, with the API container limited to 1 CPU and 2 GiB. **Runner measurements, not production ones.** No latency thresholds |

N+2 and N+2-broken are commits made on the runner only, never pushed. After every stage the rehearsal checks that no API container (including one-off ones) runs during backups and restores, that the cron entries are paused and restored exactly, the volume names, the running image, the configuration hash, and that **no Caddy container exists**.

**How results are verified:**
- **Full state.** At every boundary where nothing writes (backups, failed steps, restores, container lifecycle tests), the rehearsal compares **every row** of `alembic_version`, `users`, `clothing_items`, `outfits` and `outfit_items`, and **every entry of the image volume** (type, mode, owner and SHA-256), with the state captured when the backup was taken or just before the failing step. Smoke-test, end-to-end and benchmark activity happens between these boundaries, never across one. The persistent fixtures' API responses are compared too.
- **Restore failure evidence (negative B).** While the README's step 3 runs, and only then, the rehearsal sets `log_statement = 'mod'` on the disposable database's `fitch` role, so PostgreSQL logs the restore's own statements. The run must show `DROP`, `CREATE TABLE` and `COPY` statements, then no post-data statement (no index or constraint creation), and the truncation error from `pg_restore`. The full state must still be identical afterwards: the single transaction rolled back. The setting is reset and the reset checked. Production never uses this setting.
- **Sensitive data stays on the runner.** Full states contain password hashes. Only row counts, file counts and a SHA-256 fingerprint are reported, and differences name the place, never the value.

**What's uploaded, and cleanup:**
- **Artifact scan.** Before anything is published (job summary or artifact), every result file must be on the allowlist and UTF-8 text. It must contain none of the run's generated passwords and secrets, bearer tokens, JWTs, credential-bearing URLs, password hashes or secret assignments. Otherwise nothing is uploaded and the job fails.
- **Cleanup removes only what the run created.** The rehearsal records each resource just before creating it, after checking it didn't exist: `~/Fitch`, `~/fitch-releases`, the crontab, the Compose project's containers, volumes and networks, staging volumes, image tags, and its private files. Cleanup removes exactly those, then checks they're gone. If the rehearsal refuses to start because, for example, `~/Fitch` already exists, that directory is never touched.

**How the procedures are extracted.** Each procedure block above is preceded by a marker, `<!-- rehearsal: NAME -->`, that the rehearsal looks up. The README of the release commit is copied before anything is checked out, so older versions never change the procedures under test. `tests/test_docs.py` checks every marker exists exactly once, in order, on a `bash` block that passes `bash -n`. **Keep the markers when editing a procedure.** Unknown, duplicate, missing or malformed markers, and any `<placeholder>` left in a block, stop the rehearsal.

**The only text changes made to a procedure**, for the disposable environment:

| Procedure (marker) | README text | Replaced with |
| --- | --- | --- |
| `release-build` | `<full-approved-commit-sha>` | The release commit's full SHA (N+1, N+2 or N+2-broken) |
| `release-health` | `https://api.fitch.live` | `http://127.0.0.1:8000`: the API port published on the runner (there's no Caddy and no TLS) |
| `offsite-copy` | `scp -r <user>@<droplet>:fitch-releases/<RELEASE>/backup` | `cp -r ~/fitch-releases/<RELEASE>/backup`, a local copy instead of a transfer |
| `offsite-copy` | `<RELEASE>` | The release directory's name |
| `restore-prepare` | `<RELEASE>` | The name of the release directory holding the backup set to restore |

Otherwise the blocks run exactly as written: from a script file with `set -e` added in front (as an operator stops at the first error), in `~/Fitch`, with `RELEASE_DIR`, `RESTORE_FROM` and `RELEASE_COMMIT` kept between blocks as in one shell. The environment differs from the Droplet in these ways only: a unique `COMPOSE_PROJECT_NAME`, a throwaway `.env`, a test crontab (an unrelated entry plus a dummy image cleanup entry), and the clone's `origin` is the runner's checkout. Commands the README gives inline rather than in a block (`docker compose stop api` when a release fails, `crontab "$RELEASE_DIR/crontab.before"` after a rollback or restore) are run as written.

**Not covered by the rehearsal, so still unverified:** Caddy, public HTTPS and certificates (Caddy is never started; the `api` configuration hash doesn't cover Caddy's loaded configuration); `gh run list` in release step 1; an actual transfer off the Droplet (`scp`); the production infrastructure: the Droplet, its firewall, its resources and production performance. Those are checked in production by the owner (#15 phase 3).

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

**Still open in Issue 12 (#15), required before the production release:**
1. **Production checks by the owner** (phase 3): the read-only `NULL`-column count, the actual database revision and pending migrations, resource headroom, the actual Cloud Firewall rules, backup readiness, Caddy and public HTTPS, and production performance measurements.
2. **Android acceptance** with FE-01 (#19), FE-04 (#22) and FE-10 (#28) (phase 4).

**Done in #15 phase 2:** the release, backup, restore and rollback procedures are rehearsed end to end on a disposable Docker host by `release-rehearsal.yml` ([first passing run](https://github.com/abustamante23/Fitch/actions/runs/46227559445)). See [Restoration rehearsal](#restoration-rehearsal).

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
- **Android work:**
  - production base URL: FE-01 (#19);
  - backend outfit integration: FE-04 (#22);
  - refreshing outfits after item deletion: FE-10 (#28).
- **Repository hygiene:** Gradle build output and machine-specific files (`.gradle/`, `build/`, `local.properties`) are tracked in git. Tracked in [#38](https://github.com/abustamante23/Fitch/issues/38).
>>>>>>> 20285ffc990018a8c82a7eb211f791144256976c
