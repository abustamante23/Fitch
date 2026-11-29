# Fitch Backend Status

**Issue:** #4 — Issue 01: Audit Existing Backend and Identify Missing Functionality
**Audit date:** November 16, 2026
**Code audited:** `main` at `8a05cfe`. The `updateBackend` branch's 2 unmerged commits (`4d4ebd1`, `d4ba771`) touch DB config, models and schemas, but the same functionality is already on `main` (e.g. `backend/db.py` reads `DATABASE_URL` from the environment). There is no backend code anywhere other than `main`.

This is a documentation-only change; no backend code, migrations or tests were modified.

> **How to read this document:** sections 1–10 are the **original audit of November 16, 2026**. They describe the code at that time and use the issue numbering from before the backend issues were renumbered. The dated update notes below record what changed since. For the current state, start with the latest update (#14) and [Current status](#current-status-november-28-2026).

> **Update (November 24, 2026, issue #10):** image upload, storage, retrieval, replacement, deletion and cleanup are now implemented. `clothing_items.image_uri` was replaced by `image_key` (migration `20261124_0003`), and the API computes `image_uri`. This resolves D2 and the server side of D3. See README "Wardrobe images". Findings below are otherwise as of the audit date.

> **Update (November 25, 2026, issue #9):** `GET /items/{id}` now exists, and `POST`/`PUT /items` validate their input (name, category, pattern, color length, strict 1-10 integers, strict boolean, notes length), returning `422` for invalid values. `GET /items?status=` only accepts `CLEAN` or `DIRTY`. `POST /items` returns `201` and `DELETE /items/{id}` returns `204` with no body (finding D10 resolved by aligning with the outfit routes). Item routes have regression tests in `tests/test_items.py`. The color format (`primary_color` free text vs. hex for scoring) is deferred to #11. See README "Wardrobe items".

> **Update (November 26, 2026, issue #12):** finding D1 is resolved. Deleting an item still removes it from saved outfits, keeps the other items in order, and now also deletes outfits left with no items, in the same transaction. On PostgreSQL the affected outfits are locked (ascending id) before their links are removed, `DELETE` and `PATCH /outfits/{id}` lock their outfit first, and `PATCH` and `POST /outfits` build their response before committing. The specific overlapping-request cases that are protected and tested are listed in README "Saved outfits and item deletion": two deletions emptying one outfit, outfit delete/rename versus item deletion in both orders, and outfit creation followed by an item deletion that empties it. Tests: `tests/test_outfit_integrity.py` (policy, response contract and rollback on SQLite and PostgreSQL, concurrency on PostgreSQL with a 20 s database lock timeout; CI requires all 16 PostgreSQL tests to run). Not covered and tracked in #15: `POST /outfits` failing with `500` when the item deletion commits first, and `GET /outfits` / `GET /outfits/{id}` seeing a mix of before and after during an item deletion. Outfits emptied before this change are not removed; README "Saved outfits and item deletion" has a read-only query to find them (production check deferred to #14). The pre-existing `500` when `POST /outfits` races an item deletion is tracked in #15.

> **Update (November 26, 2026, issue #11):** `GET /items/outfits` now has a documented response (`response_model`). Each recommendation has the raw `score`, `item_ids` and `items` (id, name, category, stored `primary_color`, resolved `color_hex`, pattern, `image_uri`) in TOP, BOTTOM, SHOES order, plus the original `top`/`bottom`/`shoes` and id fields. Ordering is deterministic (score descending, then top, bottom and shoes id), with at most 10 recommendations; `200 []` when a category has no clean item. Color names (a fixed list plus aliases) and `#RGB` are resolved to hex for scoring (`backend/colors.py`), so colors sent by the app no longer all score as gray; stored values are unchanged and unknown values keep the gray fallback. Category and status are matched ignoring case. Only TOP, BOTTOM and SHOES are used; OUTERWEAR is excluded. Recency has no effect because nothing sets `last_worn_at`. `GET /items?status=` matches stored statuses the same way, so it agrees with generation on which items are clean. An older row with `NULL` formality is scored as 5. Generation is about 1.6 to 1.8 times faster with identical scores (lazy top-10 selection, cached color conversion); time still grows with tops × bottoms × shoes. Tests: `tests/test_outfit_generation.py`. See README "Outfit generation".

> **Update (November 26, 2026, issue #14):** documentation, configuration reference, CI and production records.
> - **API reference:** every endpoint is now documented in [`docs/api.md`](api.md): 22 operations (21 API routes plus `GET /health`). Each has authentication, status codes, errors, and request and response examples. The JSON examples were captured from a running server and are checked against the Pydantic schemas by `tests/test_docs.py`. The image upload `409` and `413` messages come from the source code and are covered by `tests/test_images.py`; they weren't reproduced against a running server. It also covers the Android contract and an end-to-end `curl` walkthrough that was run unmodified against a local server.
> - **README:** restructured as the onboarding and operations guide. It covers architecture (from `compose.yaml`), the module map, prerequisites, a tested quickstart, and one environment-variable table (the 9 configuration variables plus the CI-only `SMOKE_BASE_URL` and `COMPOSE_PROJECT_NAME`). It also covers testing, CI, the first DigitalOcean deployment, the release procedure with backups, smoke test and rollback, troubleshooting, and known limitations. Sections that earlier PRs and the FE-04 hand-off link to are kept as short stubs pointing to `docs/api.md`.
> - **Docs tests:** `tests/test_docs.py` (10 tests) fails if `docs/api.md` misses or invents a route, documents one twice, or has wrong success codes, authentication requirements, or request and response examples that don't match the Pydantic schemas. It also fails if an environment variable used by the code, Compose or `.env.example` is undocumented, or if an internal link or a previously shared README anchor breaks.
> - **CI:** `.github/workflows/backend-validation.yml` now also runs on every push to `main`. Pull-request runs share one concurrency group per pull request, so superseded runs are cancelled. Runs on `main` and manual runs each get their own group (the run id), so they're never cancelled or replaced.
> - **`.env.example`:** aligned with the README (`app_user`), with no credentials.
> - **Production procedures** (README "Releasing an update", "Backup and restore"):
>   - **Release:** a release sequence that stops the old API before backups and migrations, and keeps it offline until the database is verified.
>   - **Backup:** one coordinated database-and-image backup with all writers stopped, a checksum manifest, and a check that every image the database references is in the archive.
>   - **Restore:** transactional `pg_restore`, with images staged and verified before replacing the live volume.
>   - **Identification:** running images and volumes are read from the running containers, and the rollback image is tagged and checked.
>
>   **None of these has been executed against production.** Since #15 phase 2 they're rehearsed end to end on a disposable Docker host by `release-rehearsal.yml` ([first passing run](https://github.com/abustamante23/Fitch/actions/runs/46227559445)); see the phase 2 update below.
> - **Smoke test:** `scripts/smoke_test.py` (standard library only) asserts exact statuses and data and cleans up after itself. `tests/test_smoke_script.py` runs it against a local server, including deliberately wrong expectations that must fail.
> - **Production server**, verified by the project owner over SSH: Ubuntu 24.04.5 LTS, 1 vCPU, about 2 GB RAM (1.9 GiB), **no swap**, 48 GB disk (4 GB used and 1.4 GiB memory available at inspection), Docker Engine 29.10.0, Docker Compose v5.8.0, DigitalOcean Cloud Firewall (UFW inactive). The individual Cloud Firewall rules weren't inventoried.
> - **Production empty-outfit check (inherited from #12): complete.** The project owner ran the read-only query (`BEGIN READ ONLY; SELECT count(*) … WHERE NOT EXISTS (… outfit_items …); COMMIT;`) against the production database `fitch`. Result: **0 empty saved outfits**. No data was changed, and no cleanup or data migration is needed.
> - **Secrets audit:** the git history was scanned with `detect-secrets` and a supplementary pattern check. The methodology, scope and tool limitations are recorded in the #14 pull request. No unresolved active credential exposures were identified.
> - **Repository hygiene:** tracked `.gradle/`, `build/` and `local.properties` files are handed to [#38](https://github.com/abustamante23/Fitch/issues/38).

> **Update (November 28, 2026, issue #15, phase 1):** four defects fixed, with no database migration and no change to stored data.
> - **Outfit-creation race:** `POST /outfits` now locks the requested items (`FOR KEY SHARE`, ascending id, only the caller's items) until commit. An item deletion committing first now gives `404`, not a foreign-key `500`; outfit creations sharing items don't block each other.
> - **Consistent outfit reads:** `GET /outfits` and `GET /outfits/{outfit_id}` each read everything in one SQL statement, so a response reflects one snapshot and `item_ids` always match `items`.
> - **Legacy `NULL` columns:** item responses default `pattern`, `formality`, `warmth` and `waterproof`, and return `null` for unknown `status` and `created_at` instead of failing with `500`. Reading never writes the defaults back. Compatible with the Android models.
> - **Windows:** test subprocesses use `sys.executable`, so the suite also passes with the Microsoft Store Python.
>
> Tests: `tests/test_legacy_items.py` and new PostgreSQL concurrency tests in `tests/test_outfit_integrity.py` (CI now requires 23 PostgreSQL outfit tests). Phases 2–4 remain open, and #15 stays open until they're done.

> **Update (issue #15, phase 2):** `.github/workflows/release-rehearsal.yml` rehearses the README's release, backup, restore and rollback procedures end to end on a disposable GitHub runner, never on production. The procedures are extracted from the README by `<!-- rehearsal: … -->` markers, with five documented substitutions. It covers a normal release, a schema-changing release refused by the rollback checks and recovered by restore and rollback, a failing migration rolled back without restore, a standalone backup and restore, persistence across container restart, removal and recreation, three further negative recovery tests (checksum mismatch, corrupted dump, missing image), full database and image-volume comparisons at every backup and restore boundary, an end-to-end API check and a benchmark on a 1-CPU, 2-GiB container. Details: README "Restoration rehearsal". Release step 3 no longer stops when the new image is identical to the running one (a configuration-only release). The rehearsal found and corrected one defect in the procedures: multi-step blocks passed their script on standard input, so `docker compose exec`/`run` inside them could swallow the rest of a block, which then stopped silently with exit status 0. First passing run: [run 46227559445](https://github.com/abustamante23/Fitch/actions/runs/46227559445). The rehearsal must pass for each release commit. Caddy, public HTTPS, a real off-Droplet transfer and production measurements remain for phase 3.

## Current status (November 28, 2026)

| Area | Status |
| --- | --- |
| Accounts, JWT security | Complete (#13) |
| Wardrobe items, validation | Complete (#9) |
| Images | Complete (#10) |
| Saved outfits and item deletion | Complete (#12) |
| Outfit generation API | Complete (#11) |
| Docker, Compose, Caddy configuration | Complete (#31) |
| Documentation, CI on `main` | Complete with #14 (this update) |
| End-to-end validation and release blockers | **Open: #15.** Phase 1 (defect fixes: the `POST /outfits` race, consistent outfit reads, `NULL` legacy columns, the Windows test portability) is merged. Phase 2 (disposable Docker rehearsal, `release-rehearsal.yml`) passes end to end and is in review. Still to do: phase 3 (production checks and release by the owner, including the read-only `NULL`-column count and performance measurements), phase 4 (Android acceptance with #19, #22, #28) |
| Android integration | Open: FE-01 #19 (production base URL), FE-04 #22 (backend generation), FE-10 #28 (refresh after deletion) |
| Repository hygiene | Open: #38 |
| Production deployment | **Not yet updated.** Nobody has verified that production runs the latest reviewed `main`, and the next release is deferred until #15 is done and reviewed |

## How this audit was done

| Method | Detail |
| --- | --- |
| Static review | Every file in `backend/` (10 modules, about 1,000 lines), both Alembic migrations, `alembic/env.py`, `tests/test_api.py`, `requirements.txt`, `.env.example`, `README.md`. |
| Existing tests | `pytest tests/` in a clean virtualenv (Python 3.12, FastAPI 0.163.1, SQLAlchemy 2.1.8, Pydantic 2.14.3, Alembic 1.20.1). |
| PostgreSQL check | A throwaway `postgres:16` Docker container: `alembic upgrade head`, `alembic current`/`heads`, `alembic check` (model vs. schema drift), and a constraint dump from `pg_constraint`. |
| Behavioral probe | A script that drove the app through FastAPI's `TestClient` against that PostgreSQL database to exercise behavior the tests don't cover (validation, cross-user access, cascades, generation output, OpenAPI). The container was removed afterwards. |

Evidence labels used throughout:
- **Verified**: observed by running tests, migrations or the probe.
- **Static**: read directly from the code.

Paths are relative to the repo root.

---

## 1. Summary

The backend is **further along than the open issue list suggests**. User accounts, saved-outfit CRUD, authorization and migrations are essentially done and covered by passing tests. The real gaps are:

| Area | Status |
| --- | --- |
| User accounts / auth | **Complete** (minor hardening gaps) |
| Wardrobe item CRUD | **Partial**: no single-item read, almost no input validation |
| Image handling | **Missing**: only a free-text `image_uri` column; no upload, storage or serving. *Resolved by #10.* |
| Outfit generation | **Partial**: a working scoring engine, but it ignores outerwear, is case-sensitive on category, and returns minimal display data |
| Saved outfits | **Complete** (one behavior decision outstanding) |
| Database / migrations | **Complete** on PostgreSQL; no drift. Minor constraint gaps. |
| Automated tests | **Partial**: 12/12 pass, SQLite only, no item or generation coverage |
| Deployment (Docker, HTTPS) | **Missing** |
| Documentation | **Partial**: README covers setup, auth and outfits, but not items, images or deployment |

**Correction to `docs/frontend-audit-report.md`:** that report inferred that deleting a wardrobe item used in a saved outfit would fail with a foreign-key error (its item P1-8 and risk #8). **Testing against PostgreSQL showed the opposite: the delete succeeds** (§7, finding D1). The ORM relationship `ClothingItem.outfit_items` uses `cascade="all, delete-orphan"` (`backend/models.py:44`), so it deletes the outfit links before the item. The remaining issue is different: outfits can be left with fewer items, or none.

---

## 2. Architecture and stack

| Component | Detail |
| --- | --- |
| Framework | FastAPI. The app is defined in `backend/main.py` and includes three routers: `routes_auth`, `routes_items`, `routes_outfits`. |
| ORM / DB | SQLAlchemy (declarative) in `backend/db.py`. `DATABASE_URL` is read from the environment or `.env` (`db.py:9-11`), **falling back silently to `sqlite:///./Fitch.db`** if it isn't set. |
| Migrations | Alembic. `alembic/env.py:18` takes the URL from `backend.db.DATABASE_URL`. Two revisions at the audit: `20261013_0001` (initial schema) → `20261029_0002` (`users.updated_at`). *Since then:* `20261124_0003` (image keys, #10). |
| Auth | Argon2 password hashing (`argon2-cffi`) and HS256 JWT bearer tokens (`PyJWT`), in `backend/auth.py`. |
| Generation | `backend/outfit_engine.py` (builds combinations) and `backend/scoring.py` (color, pattern, formality and recency scoring). |
| Config | `JWT_SECRET_KEY` (required, ≥ 32 bytes, `auth.py:15-19`), `JWT_ALGORITHM` (default HS256), `ACCESS_TOKEN_EXPIRE_MINUTES` (default 60), `DATABASE_URL`. |
| Not present | CORS middleware (correctly absent for a native client), logging config, rate limiting. *At the audit, file upload handling and a Dockerfile/Compose setup were also missing; both now exist: image upload in #10, and `Dockerfile`, `compose.yaml` and `Caddyfile` in #31. There's still no static file route: images are served only through the authenticated endpoint.* |
| Housekeeping | `backend/_init_.py` is an empty stray file (single underscores), separate from the real `backend/__init__.py`. `routes_items.py:15-20` defines its own `get_db`, duplicating the one in `auth.py:27-32`. `pytest` and `httpx` are needed to run the tests but **aren't in `requirements.txt`**. |

---

## 3. Endpoint reference

All 18 routes below are present in `/openapi.json` (*Verified*). The `Auth` column means a `Authorization: Bearer <JWT>` header is required; without it the route returns `401 {"detail":"Not authenticated"}`. Validation failures return FastAPI's standard `422 {"detail":[{type, loc, msg, input}, …]}`.

### Health

| Method & path | Auth | Request | Success | Errors | Source |
| --- | --- | --- | --- | --- | --- |
| `GET /health` | No | (none) | `200 {"status":"ok"}` | (none) | `main.py:13-15` |

### Authentication (`/auth`)

| Method & path | Auth | Request body | Success | Errors | Source |
| --- | --- | --- | --- | --- | --- |
| `POST /auth/register` | No | `UserCreate {email: EmailStr, display_name: str (1–100), password: str (8–128)}` | `201 UserPublic {id, email, display_name, created_at, updated_at}` | 409 `Email already registered`; 422 | `routes_auth.py:12-33` |
| `POST /auth/login` | No | `UserLogin {email: EmailStr, password: str}` | `200 {access_token, token_type:"bearer"}` | 401 `Invalid credentials`; 422 | `routes_auth.py:36-45` |
| `GET /auth/me` | Yes | (none) | `200 UserPublic` | 401 | `routes_auth.py:48-50` |
| `PATCH /auth/password` | Yes | `{current_password (8–128), new_password (8–128)}` | `204` | 401 wrong current password; 400 new == current; 422 | `routes_auth.py:53-71` |

Emails are trimmed and lowercased on register and login, so login is case-insensitive (*Verified*). The JWT payload is `{sub: user_id, token_type: "access", exp}`, and all three claims are required when decoding (`auth.py:46-73`).

### Wardrobe items (`/items`)

`ClothingItemCreate` (`schemas.py:7-17`) has these fields:
- Required: `name: str`, `category: str`, `primary_color: str`
- Optional with defaults: `pattern = "SOLID"`, `formality = 5`, `warmth = 5`, `waterproof = false`
- Optional, nullable: `image_uri`, `notes`, `user_id` (ignored)

`ClothingItemRead` (`schemas.py:20-36`) adds `id`, `user_id`, `status`, `last_worn_at` and `created_at`.

| Method & path | Auth | Request | Success | Errors | Source |
| --- | --- | --- | --- | --- | --- |
| `POST /items` | Yes | `ClothingItemCreate` | **`200`** `ClothingItemRead` (not 201) | 422 | `routes_items.py:23-34` |
| `GET /items?status=` | Yes | optional `status` query (exact, case-sensitive match) | `200 [ClothingItemRead]` (caller's items only) | (none) | `routes_items.py:56-65` |
| `PUT /items/{item_id}` | Yes | `ClothingItemCreate`, which means a **full replacement**: `name`, `category` and `primary_color` are required even when only one field changes | `200 ClothingItemRead` | 404 `Item not found` (missing or another user's item); 422 | `routes_items.py:37-53` |
| `DELETE /items/{item_id}` | Yes | (none) | **`200 {"message":"Item deleted successfully"}`** (outfits use 204) | 404 | `routes_items.py:108-120` |
| `POST /items/{item_id}/clean` | Yes | (none) | `200 ClothingItemRead` (status `CLEAN`) | 404 | `routes_items.py:68-80` |
| `POST /items/{item_id}/dirty` | Yes | (none) | `200 ClothingItemRead` (status `DIRTY`) | 404 | `routes_items.py:83-95` |
| `POST /items/laundry/reset` | Yes | (none) | `200 {"message":"All items set to CLEAN"}` | (none) | `routes_items.py:98-105` |
| `GET /items/outfits` | Yes | (none) | `200` list of up to 10 `{top, bottom, shoes, top_id, bottom_id, shoes_id, item_ids}`. **No `response_model`.** | (none) | `routes_items.py:123-132`, `outfit_engine.py:7-47` |
| ~~`GET /items/{item_id}`~~ | n/a | n/a | **Not implemented**: returns `405 Method Not Allowed` (*Verified*) | n/a | n/a |

### Saved outfits (`/outfits`)

| Method & path | Auth | Request | Success | Errors | Source |
| --- | --- | --- | --- | --- | --- |
| `POST /outfits` | Yes | `OutfitCreate {outfit_name: str (1–255), item_ids: [int] (≥ 1)}` | `201 OutfitRead {id, outfit_name, item_ids, created_at}`; item order kept through `display_order` | 400 blank name / duplicate ids; 404 any item missing or not owned; 422 | `routes_outfits.py:27-60` |
| `GET /outfits` | Yes | (none) | `200 [OutfitRead]`, newest first | (none) | `routes_outfits.py:63-69` |
| `GET /outfits/{outfit_id}` | Yes | (none) | `200 OutfitDetailResponse` (`OutfitRead` plus `items: [ClothingItemRead]` in order) | 404 | `routes_outfits.py:72-99` |
| `PATCH /outfits/{outfit_id}` | Yes | `OutfitUpdate {outfit_name}` (rename only) | `200 OutfitRead` | 400 blank; 404; 422 | `routes_outfits.py:102-119` |
| `DELETE /outfits/{outfit_id}` | Yes | (none) | `204` (also deletes its `outfit_items` rows) | 404 | `routes_outfits.py:122-135` |

---

## 4. Data model and constraints

Tables are created by `alembic/versions/20261013_0001_merged_schema.py`, plus `users.updated_at` from `20261029_0002`.

| Table | Columns (nullability) | Keys / constraints (as in PostgreSQL, *Verified*) |
| --- | --- | --- |
| `users` | `id`, `email` (NOT NULL), `display_name` (NOT NULL), `password_hash` (NOT NULL), `created_at` (NOT NULL), `updated_at` (NOT NULL) | PK `id`; unique index `ix_users_email` |
| `clothing_items` | `id`, **`user_id` (NULLABLE)**, `name`, `category`, `primary_color` (NOT NULL); `pattern`, `image_uri`, `notes`, `formality`, `warmth`, `waterproof`, `status`, `last_worn_at`, **`created_at` (all NULLABLE)** | PK; FK `user_id → users.id` (**no ON DELETE**) |
| `outfits` | `id`, `user_id` (NOT NULL), `outfit_name` (NOT NULL), `created_at` (NOT NULL) | PK; FK `user_id → users.id` (**no ON DELETE**) |
| `outfit_items` | `id`, `outfit_id`, `item_id`, `display_order` (all NOT NULL) | PK; `UNIQUE(outfit_id, item_id)`; FK `item_id → clothing_items.id` and `outfit_id → outfits.id` (**no ON DELETE**) |

- **Model vs. migration drift:** none. `alembic check` reports "No new upgrade operations detected" (*Verified*, PostgreSQL 16).
- **Migration state:** `alembic upgrade head` succeeds on an empty PostgreSQL database, and `alembic current` == `alembic heads` == `20261029_0002` (*Verified*).
- **Deletes are cascaded by the ORM, not the database.** `Outfit.outfit_items` and `ClothingItem.outfit_items` use `cascade="all, delete-orphan"` (`models.py:44, 60`). This works through the API (*Verified*), but a raw SQL `DELETE` of an item or outfit would hit the foreign keys.
- **Missing constraints:**
  - `clothing_items.user_id` is nullable, so an ownerless item is possible at the database level.
  - No `CHECK` constraints on `category`, `pattern`, `status`, `formality` (1–10) or `warmth` (1–10).
  - `created_at` is nullable on `clothing_items`.
  - Users can't be deleted at all: there's no endpoint, and the foreign keys have no cascade.
- **Fields some issues mention that don't exist:** there is **no `season` column** (#6, #8 mention one) and **no `photo_url` column** (#6, #7). The image column is `image_uri`.
- **Never written:** `last_worn_at` is read by the recency scoring (`scoring.py:234-263`), but **no endpoint ever sets it**, so recency always scores every item as "never worn" (*Static*).

---

## 5. Feature status matrix

| Feature | Status | Evidence | Gaps |
| --- | --- | --- | --- |
| Registration | Complete | `routes_auth.py:12-33`; tests `test_register_new_user_and_login`, `test_duplicate_email_rejected` | A whitespace-only `display_name` is accepted and stored as `""`: `min_length` is checked before `.strip()` (*Verified*) |
| Login / JWT | Complete | `routes_auth.py:36-45`, `auth.py:46-88`; tests for invalid login and expired/tampered JWTs | No refresh token (acceptable for MVP) |
| Current user | Complete | `GET /auth/me`; test `test_invalid_login_and_auth_me` | (none) |
| Change password | Complete | `PATCH /auth/password`; test `test_change_password_authenticated_flow` | (none) |
| Password security | Complete | Argon2 (`auth.py:23,35-43`); test `test_password_stored_hashed`; `password_hash` never in responses (tested) | (none) |
| Create item | Partial | `POST /items` (*Verified*) | No validation (*Verified*): empty `name` accepted, any `category` (e.g. `HAT`, lowercase `top`), `formality: 99`, any `primary_color` text (e.g. `Blue`), any `image_uri` string (e.g. `../../etc/passwd`). Returns 200, not 201. |
| List items | Complete | `GET /items`, user-scoped; test `test_user_cannot_access_other_users_wardrobe_or_generation` | `status` filter is case-sensitive (`?status=clean` → `[]`, *Verified*) |
| Read single item | **Missing** | `GET /items/{id}` → 405 (*Verified*) | Needs an endpoint |
| Update item | Partial | `PUT /items/{id}`, owner-scoped (cross-user → 404, *Verified*) | Full replacement only; no partial update; same validation gaps as create; **no test** |
| Delete item | Complete | `DELETE /items/{id}`, owner-scoped (*Verified*); removes outfit links via the ORM cascade (*Verified*) | Can leave saved outfits with fewer or zero items (§7 D1); **no test** |
| Laundry status | Complete | clean/dirty/reset endpoints, owner-scoped (*Verified*) | **No test**; not used by the Android app |
| Image upload / storage / serving | **Missing** (*resolved by #10*) | Only the `image_uri` string column | Needs a multipart upload endpoint, file validation, storage directory, static serving and cleanup (issue #7) |
| Outfit generation | Partial | `GET /items/outfits` → `generate_outfits()`; user-scoped (tested); excludes DIRTY items (*Verified*) | Considers **only TOP/BOTTOM/SHOES**, so OUTERWEAR is ignored (`outfit_engine.py:19-21`). Exact uppercase category match, so lowercase `top` items are silently excluded (*Verified*). Color scoring expects hex but accepts names, which score as neutral gray (`scoring.py:22-24`). Returns `[]` with no reason when the wardrobe is insufficient. Response has names and ids only (no image, color or category). Recency data never populated. No response schema (`GeneratedOutfitItem` in `schemas.py:109-117` is unused). |
| Save outfit | Complete | `POST /outfits`; tests `test_saved_outfit_workflow_and_order`, `test_outfit_validation_and_partial_record_guards` | (none) |
| List / detail outfits | Complete | `GET /outfits`, `GET /outfits/{id}` (tested) | (none) |
| Rename outfit | Complete | `PATCH /outfits/{id}` (tested) | Can't change an outfit's items |
| Delete outfit | Complete | `DELETE /outfits/{id}` (tested) | (none) |
| Authorization / ownership | Complete | Every item and outfit route depends on `get_current_user`; owner checks on all by-id routes (tests plus probe: cross-user PUT/DELETE/dirty → 404) | (none) |
| Migrations | Complete | §4 | Constraint gaps (§4) |
| CORS | Not configured | No `CORSMiddleware` | Not needed for the native Android client; only matters for browser clients |
| Deployment | **Missing** | No Dockerfile, Compose, reverse proxy or backup config | Issue #12 |

---

## 6. Test results

```
pytest tests/  →  12 passed, 48 warnings in 15.05s   (Verified)
```

| Test | Covers |
| --- | --- |
| `test_register_new_user_and_login` | Register, login, no `password_hash` in response |
| `test_duplicate_email_rejected` | 409 on duplicate email |
| `test_password_stored_hashed` | Argon2 hash in DB |
| `test_invalid_login_and_auth_me` | 401 on bad password; `/auth/me` |
| `test_expired_and_tampered_jwt_rejected` | Expired and tampered JWT → 401 |
| `test_change_password_authenticated_flow` | Password change paths |
| `test_user_cannot_access_other_users_wardrobe_or_generation` | Item list and generation isolation |
| `test_saved_outfit_workflow_and_order` | Create/list/detail outfit, item order |
| `test_outfit_validation_and_partial_record_guards` | Outfit validation, cross-user item rejection, no partial records |
| `test_user_cannot_modify_or_delete_other_users_outfit` | Outfit ownership |
| `test_rename_and_delete_outfit_only_changes_targeted_record` | Rename and delete isolation |
| `test_without_auth_requests_are_rejected` | 401 without a token |

**How the tests run:** each test gets a fresh SQLite file under `tmp_path`, with `python -m alembic upgrade head` run as a subprocess (`tests/test_api.py:12-50`). This needs `pytest` and `httpx` installed, which `requirements.txt` doesn't list, and a `python` executable on `PATH`.

**Warnings:** `datetime.utcnow()` is deprecated (`models.py:14-15,41,57`; `scoring.py:241`). Starlette also warns that its `TestClient` is moving from `httpx` to `httpx2`. Neither is failing today.

**Coverage gaps:**
- No tests for item create validation, `PUT /items`, `DELETE /items`, the clean/dirty/reset endpoints, or the content and ranking of generated outfits.
- Nothing tests deleting an item that belongs to an outfit, or images.
- **All tests run on SQLite**, which doesn't enforce foreign keys by default. PostgreSQL behavior was checked only by this audit's one-off probe.

---

## 7. Known limitations and defects

Ranked by impact on the MVP.

| # | Severity | Finding | Evidence |
| --- | --- | --- | --- |
| D1 | Medium | Deleting an item removes it from saved outfits silently, so outfits can end up with **zero items** and still appear in `GET /outfits`. The behavior needs a product decision (block the delete, delete empty outfits, or keep and flag them). | *Verified* on PostgreSQL: the outfit kept `item_ids: []` after both of its items were deleted |
| D2 | **High** (*resolved by #10*) | No image upload or serving; `image_uri` accepts any string. The Android app's images can't be stored server-side or shown on other devices. | `schemas.py:15`; *Verified* arbitrary string accepted |
| D3 | **High** (*server side resolved by #10; Android work in FE-02 #20*) | Android/backend field mismatch: the Android app sends `imageUri`, Pydantic silently ignores it, and `image_uri` stays `null`. | *Verified*: `POST /items` with `imageUri` → `image_uri: null` |
| D4 | Medium | No item input validation: empty names, unknown or lowercase categories, out-of-range formality/warmth. Bad categories make items silently invisible to generation. | *Verified* (§5) |
| D5 | Medium | Generation ignores OUTERWEAR, gives no reason when it returns `[]`, returns no display data, and its color scoring expects hex while the Android app sends color names. | `outfit_engine.py:19-21`, `scoring.py:22-24`; *Verified* |
| D6 | Medium | `.env.example`'s placeholder `JWT_SECRET_KEY=REPLACE_WITH_SECURE_RANDOM_SECRET` is 33 bytes, so it **passes** the ≥ 32-byte check. A deployment that forgets to change it runs with a publicly known signing key. | `.env.example:3`, `auth.py:18` |
| D7 | Low | `GET /items/{id}` is missing (405). | *Verified* |
| D8 | Low | `PUT /items/{id}` requires every required field; there's no partial update. | *Verified* (422 on `{name}` only) |
| D9 | Low | A whitespace-only `display_name` is stored as an empty string. | *Verified* |
| D10 | Low | Inconsistent status codes: `POST /items` returns 200 while `POST /outfits` returns 201; `DELETE /items` returns 200 with a body while `DELETE /outfits` returns 204. | §3 |
| D11 | Low | `last_worn_at` is never set, so the recency part of the score is constant. | §4 |
| D12 | Low | If `DATABASE_URL` is unset, the app silently falls back to SQLite `./Fitch.db`, which can hide a misconfigured deployment. | `db.py:11` |
| D13 | Low | Housekeeping: stray `backend/_init_.py`, duplicate `get_db`, unused schemas (`ClothingItemSummary`, `GeneratedOutfitItem`) and helper (`score_outfit_detailed`), test dependencies missing from `requirements.txt`, deprecated `utcnow()`. | §2, §6 |

No 500 errors or leaked internal details were seen during the probe.

---

## 8. MVP comparison

| MVP pillar | Required capability | Backend status |
| --- | --- | --- |
| **User accounts** | Register, log in, authenticated access, secure passwords | ✅ Complete and tested |
| **Digital wardrobe management** | Add, view, edit, delete items with attributes and photos | ⚠️ Partial: CRUD works (except single-item GET) with ownership enforced, but **photos are not supported** and input isn't validated |
| **Outfit generation** | Generate outfits from the user's own items; save and view them | ⚠️ Partial: scored generation exists but is narrow (3 categories, minimal output, not used by the Android app); saving and viewing are ✅ complete |

**Minimum backend work to meet the MVP:**
1. Image upload and serving (#7), and fix the `image_uri` contract with Android (#13).
2. Item validation (category, name, ranges) and `GET /items/{id}` (#6).
3. Decide how item deletion should affect saved outfits (#6/#9).
4. Broaden the generation output: display fields, outerwear, a reason when nothing can be generated (#8).
5. Deployment (#12).

---

## 9. Cross-reference with other backend issues

Each row says what is **already implemented** (with evidence), so the issue can be trimmed or closed.

| Issue | Already implemented | Remaining | Suggested action |
| --- | --- | --- | --- |
| **#5** Synchronize Alembic Migrations | `env.py` reads `DATABASE_URL` from the environment (`alembic/env.py:18` via `db.py:9-11`); `upgrade head` succeeds on PostgreSQL 16; `current == heads`; `alembic check` finds no drift; all 4 MVP tables, foreign keys and the unique constraint exist (*Verified*) | Decide on database-level `ON DELETE` rules; make `clothing_items.user_id` NOT NULL; add a schema verification test; apply to the team's real dev database (not accessible to this audit) | **Mostly done.** Narrow to the constraint changes and the dev-DB check. |
| **#6** Complete Wardrobe Item CRUD | Create, list, update and delete; user association; ownership on every by-id route (cross-user → 404); 404 for invalid ids; deleting an item used in outfits keeps the DB consistent through the ORM cascade (*Verified*) | `GET /items/{id}`; field validation; consistent 201/204 codes; tests for item CRUD. Note: there is **no `season` field** and the photo field is `image_uri`, not `photo_url`, so the issue text needs updating. | **Partial.** Keep open with a reduced scope. |
| **#7** Image Upload and Storage | Only an `image_uri` string column | Everything in the issue | **Not started.** Highest backend priority. |
| **#8** Complete Outfit Generation | User-scoped generation (tested); scoring on color, pattern, formality and recency; DIRTY items excluded; no duplicate items within an outfit (one per category); returns `item_ids` for saving; handles an insufficient wardrobe by returning `[]` (*Verified*) | Outerwear; display info (image, category, color) in the response; a reason when empty; case-insensitive categories; a response schema; no `season` attribute exists to use | **Partial.** |
| **#9** Saved Outfit CRUD | Create, list, detail, rename and delete; ownership; duplicate-id rejection; item existence and ownership validation; order preserved; outfit delete removes link rows; no partial records on failed create; 5 regression tests (all *Verified* passing) | Define and test what happens to an outfit when its items are deleted (D1); optional: edit an outfit's items | **Mostly done.** Close once D1 is decided. |
| **#10** Harden Authentication | Argon2 hashing; hashes never returned; secret from env with a length check; expiry and invalid-token handling; every item and outfit route requires auth; ownership on every operation; duplicate email → 409; no internal details in errors; regression tests (all tested or *Verified*) | Reject the placeholder secret (D6); strip `display_name` before validating (D9); optional rate limiting | **Mostly done.** Two small fixes. |
| **#11** Automated Tests | 12 passing tests covering auth, isolation and saved outfits | PostgreSQL test database; item CRUD, image, generation and item-delete-with-outfit tests; add `pytest`/`httpx` to requirements (or a `requirements-dev.txt`) | **Partial.** |
| **#12** Containerize and Deploy | Nothing (no Docker files) | Everything | **Not started.** |
| **#13** Prepare Endpoints for Android | All 18 routes in OpenAPI; standard FastAPI error shapes; CORS correctly absent for a native client | Fix the `imageUri`/`image_uri` contract; reachable image URLs; add display fields to generation; consistent status codes; decide whether Android should use `GET /items/outfits` (it currently generates on-device) | **Partial.** |
| **#14** API Documentation and Deployment Instructions | README covers setup, `.env`, Alembic, running uvicorn, auth endpoints with examples, outfit APIs and tests; `.env.example` exists with no real secrets | Item endpoints, image storage, Docker and DigitalOcean deployment, troubleshooting; this document's §3 can serve as the endpoint reference | **Partial.** |
| **#15** End-to-End Validation | (none, by design) | Everything; depends on #7, #12, #13 | **Not started** (final step). |

---

## 10. Recommended next steps

In order:
1. **#7 Image upload** (D2) together with **#13's image contract fix** (D3). Without these, wardrobe photos can't work.
2. **#6 item validation + `GET /items/{id}`** (D4, D7). Small effort, and it protects generation from invisible items.
3. **Decide D1** (item deletion vs. saved outfits) and close **#9**.
4. **#10 quick fixes** (D6, D9) and close it.
5. **#8 generation output**: add display fields and outerwear, or agree that the Android app's on-device generation is the MVP and narrow #8 accordingly.
6. **#11 tests**: add `requirements-dev.txt` and tests for items, generation and item deletion; optionally a PostgreSQL CI job.
7. **#12 deployment**, then **#14 docs**, then **#15 end-to-end validation**.
