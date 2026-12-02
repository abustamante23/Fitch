# Fitch API reference

The human-readable reference for the Fitch (Digital Wardrobe) REST API, for backend developers and for the Android app.

FastAPI also generates a reference from the code: the interactive docs at `/docs` (Swagger UI) and `/redoc`, and the schema at `/openapi.json`. Both describe the same API. `tests/test_docs.py` fails if this file and the application's routes, status codes, authentication requirements or example payloads disagree.

Setup, configuration, deployment and operations are in the [README](../README.md).

## Contents

- [Conventions](#conventions)
- [Endpoint summary](#endpoint-summary)
- [Health](#health)
- [Authentication](#authentication)
- [Wardrobe items](#wardrobe-items)
- [Wardrobe images](#wardrobe-images)
- [Outfit generation](#outfit-generation)
- [Saved outfits](#saved-outfits)
- [Android integration](#android-integration)
- [End-to-end walkthrough](#end-to-end-walkthrough)
- [Known limitations](#known-limitations)

## Conventions

### Base URLs

| Environment | Base URL |
| --- | --- |
| Local development | `http://127.0.0.1:8000` |
| Production | `https://api.fitch.live` (HTTPS through Caddy) |

All paths below are relative to the base URL. Request and response bodies are JSON (`Content-Type: application/json`), except image upload (`multipart/form-data`) and image download (image bytes).

### Authentication

Every endpoint except [`GET /health`](#get-health), [`POST /auth/register`](#post-authregister) and [`POST /auth/login`](#post-authlogin) needs the access token from login:

```http
Authorization: Bearer <access_token>
```

- Tokens are HS256/384/512-signed JWTs with the claims `sub` (user id), `token_type` (`access`) and `exp`.
- They expire after `ACCESS_TOKEN_EXPIRE_MINUTES`, 60 minutes by default. There's no refresh token: log in again once the token has expired.
- An authenticated request fails with `401` when:

| Situation | `detail` |
| --- | --- |
| No `Authorization` header, or not a bearer token | `"Not authenticated"` |
| Malformed, expired or wrongly signed token, wrong token type, or the user no longer exists | `"Invalid authentication credentials"` |

### Ownership

- Every wardrobe item, image and saved outfit belongs to one user. Endpoints only ever read or change the caller's own data.
- **Another user's item or outfit returns `404`, exactly like one that doesn't exist**, so ids of other users' data can't be probed.
- A `user_id` sent in a request body is ignored: the owner is always the authenticated user.

### Errors

Errors raised by the endpoints have one string field:

```json
{"detail": "Item not found"}
```

Request validation errors (`422`) come from FastAPI and list every invalid field. `loc` gives where the problem is (`body`, `query`), then the field name:

```json error
{"detail": [{"type": "less_than_equal", "loc": ["body", "formality"], "msg": "Input should be less than or equal to 10", "input": 11, "ctx": {"le": 10}}]}
```

A few endpoints also use `400` (a well-formed request that breaks a rule), `409` (a conflict) and `413`/`415` (image uploads). Each endpoint lists its own errors.

### Data formats

- **Timestamps** (`created_at`, `updated_at`, `last_worn_at`) are ISO 8601 strings in UTC **without a timezone suffix**, e.g. `"2026-11-26T23:11:00.789061"`.
- **Image URLs** (`image_uri`) are **relative** paths such as `/items/1/image?v=57a508c1`. Resolve them against the base URL, and download them **with the bearer token**: see [Wardrobe images](#wardrobe-images).
- **Ids** are integers.

## Endpoint summary

| Method | Path | Authentication | Success | Purpose |
| --- | --- | --- | --- | --- |
| GET | `/health` | none | `200` | Liveness check |
| POST | `/auth/register` | none | `201` | Create an account |
| POST | `/auth/login` | none | `200` | Get an access token |
| GET | `/auth/me` | required | `200` | The current user |
| PATCH | `/auth/password` | required | `204` | Change the password |
| POST | `/items` | required | `201` | Create a wardrobe item |
| GET | `/items` | required | `200` | List the caller's items |
| GET | `/items/{item_id}` | required | `200` | One item |
| PUT | `/items/{item_id}` | required | `200` | Update an item |
| DELETE | `/items/{item_id}` | required | `204` | Delete an item (and its image, and outfits left empty) |
| POST | `/items/{item_id}/clean` | required | `200` | Mark an item clean |
| POST | `/items/{item_id}/dirty` | required | `200` | Mark an item dirty |
| POST | `/items/laundry/reset` | required | `200` | Mark all the caller's items clean |
| POST | `/items/{item_id}/image` | required | `200` | Upload or replace an item's image |
| GET | `/items/{item_id}/image` | required | `200` | Download an item's image |
| DELETE | `/items/{item_id}/image` | required | `204` | Remove an item's image |
| GET | `/items/outfits` | required | `200` | Generate outfit recommendations |
| POST | `/outfits` | required | `201` | Save an outfit |
| GET | `/outfits` | required | `200` | List saved outfits |
| GET | `/outfits/{outfit_id}` | required | `200` | One saved outfit with its items |
| PATCH | `/outfits/{outfit_id}` | required | `200` | Rename a saved outfit |
| DELETE | `/outfits/{outfit_id}` | required | `204` | Delete a saved outfit |

## Health

### GET /health

Liveness check used by the Docker health check and by deployment smoke tests. It doesn't touch the database.

**Authentication:** none
**Success:** `200`

```json response
{"status": "ok"}
```

## Authentication

Passwords are hashed with Argon2id and stored only as a hash. No endpoint ever returns it.

### POST /auth/register

Create an account. The email is stored lowercased and trimmed, and the display name trimmed.

**Authentication:** none
**Success:** `201`

| Field | Rules |
| --- | --- |
| `email` | A valid email address. Must not already be registered (compared ignoring case) |
| `display_name` | 1–100 characters |
| `password` | 8–128 characters |

```json request
{"email": "dev@example.com", "display_name": "Dev User", "password": "Pass1234!"}
```

```json response
{"id": 1, "email": "dev@example.com", "display_name": "Dev User", "created_at": "2026-11-26T23:11:00.478831", "updated_at": "2026-11-26T23:11:00.478835"}
```

**Errors:** `409` `{"detail": "Email already registered"}`; `422` invalid fields.

### POST /auth/login

Exchange email and password for an access token.

**Authentication:** none
**Success:** `200`

```json request
{"email": "dev@example.com", "password": "Pass1234!"}
```

```json response
{"access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.<payload>.<signature>", "token_type": "bearer"}
```

**Errors:** `401` `{"detail": "Invalid credentials"}`, for an unknown email or a wrong password alike; `422` invalid fields.

### GET /auth/me

The authenticated user.

**Authentication:** required
**Success:** `200`

```json response
{"id": 1, "email": "dev@example.com", "display_name": "Dev User", "created_at": "2026-11-26T23:11:00.478831", "updated_at": "2026-11-26T23:11:00.478835"}
```

**Errors:** `401`.

### PATCH /auth/password

Change the caller's password. Tokens issued before the change stay valid until they expire.

**Authentication:** required
**Success:** `204` (no body)

```json request
{"current_password": "Pass1234!", "new_password": "NewPass1234!"}
```

Both fields must be 8–128 characters.

**Errors:**
- `401` `{"detail": "Invalid credentials"}`: wrong current password.
- `400` `{"detail": "New password must be different from current password"}`.
- `401` without a valid token.
- `422` invalid fields.

## Wardrobe items

### Item fields

`POST /items` and `PUT /items/{item_id}` take the same body:

| Field | Required | Rules |
| --- | --- | --- |
| `name` | Yes | Text, 1–100 characters after removing surrounding spaces. Whitespace-only is rejected |
| `category` | Yes | `TOP`, `BOTTOM`, `SHOES` or `OUTERWEAR`. Any case is accepted and stored upper-case. Outfit generation uses only `TOP`, `BOTTOM` and `SHOES` |
| `primary_color` | Yes | Free text, 1–32 characters after removing surrounding spaces, stored as sent. Outfit scoring understands hex values and a list of color names (see [Colors](#colors)). Other text is accepted but scores as neutral gray |
| `pattern` | No (default `SOLID`) | `SOLID`, `STRIPES`, `PLAID`, `GEOMETRIC`, `FLORAL`, `GRAPHIC`, `DOTTED`, `SUBTLE` or `HERRINGBONE`. Any case, stored upper-case |
| `formality`, `warmth` | No (default `5`) | JSON integer from 1 to 10. `5.0`, `"5"` and `true` are rejected |
| `waterproof` | No (default `false`) | JSON `true` or `false`. `"true"`, `1` and `0` are rejected |
| `notes` | No | Text up to 500 characters. Blank becomes `null` |

- **Ignored fields:** any other field, including `id`, `status`, `created_at`, `user_id` and `image_uri`. The Android app sends some of them.
- **`status`** (`CLEAN` or `DIRTY`) only changes through the clean, dirty and laundry-reset endpoints. New items are `CLEAN`.
- **Images** are added with [`POST /items/{item_id}/image`](#post-itemsitem_idimage), never through these fields.
- **Old rows:** these rules apply to requests only. Items stored before the rules existed (e.g. category `top`) are returned unchanged and can be fixed with a valid `PUT`.
- **Old rows with missing values:** the database allows `NULL` in a few columns, and rows written before validation existed (or by direct SQL) can have them. Responses fill them in, and the stored row is never changed by reading it:

  | Stored `NULL` in | Returned as | Why |
  | --- | --- | --- |
  | `pattern` | `"SOLID"` | the column and request default |
  | `formality`, `warmth` | `5` | the column and request default |
  | `waterproof` | `false` | the column and request default |
  | `status` | **`null`** | the laundry status is unknown. Such an item is treated as **not clean**: it's excluded from outfit generation and from both `?status=` filters until marked clean, dirty or reset |
  | `created_at` | **`null`** | the creation time is unknown and is never invented |

  So `status` and `created_at` in item responses can be `null`. A `PUT` writes values for the editable fields, and clean, dirty and laundry reset set `status`. The generated-outfit response is unchanged.

**Item response** (returned by the item endpoints, and inside `GET /outfits/{outfit_id}`):

```json item
{"id": 1, "user_id": 1, "name": "White Tee", "category": "TOP", "primary_color": "White", "pattern": "SOLID", "formality": 3, "warmth": 4, "waterproof": false, "status": "CLEAN", "last_worn_at": null, "created_at": "2026-11-26T23:11:00.789061", "image_uri": null, "notes": "favorite"}
```

`last_worn_at` is always `null` at present: no endpoint sets it.

### POST /items

Create an item owned by the caller.

**Authentication:** required
**Success:** `201` (the item response)

```json request
{"name": "White Tee", "category": "top", "primary_color": "White", "pattern": "solid", "formality": 3, "warmth": 4, "notes": "favorite"}
```

The response is the [item response](#item-fields) above. Note `category` and `pattern` are upper-cased.

**Errors:** `401`; `422` with one entry per invalid field. A real example:

```json error
{"detail": [{"type": "string_too_short", "loc": ["body", "name"], "msg": "String should have at least 1 character", "input": " ", "ctx": {"min_length": 1}}, {"type": "literal_error", "loc": ["body", "category"], "msg": "Input should be 'TOP', 'BOTTOM', 'SHOES' or 'OUTERWEAR'", "input": "HAT", "ctx": {"expected": "'TOP', 'BOTTOM', 'SHOES' or 'OUTERWEAR'"}}, {"type": "less_than_equal", "loc": ["body", "formality"], "msg": "Input should be less than or equal to 10", "input": 11, "ctx": {"le": 10}}, {"type": "bool_type", "loc": ["body", "waterproof"], "msg": "Input should be a valid boolean", "input": "yes"}]}
```

### GET /items

List the caller's items.

**Authentication:** required
**Success:** `200` (array of item responses; `[]` if there are none)

**Query parameter:** `status`, optional, exactly `CLEAN` or `DIRTY`.
- Any other value (including `clean`) returns `422`.
- Stored statuses are compared ignoring case and surrounding spaces, so older rows such as `clean` are included, the same way as in [outfit generation](#outfit-generation).

**Errors:** `401`; `422` invalid `status`.

### GET /items/{item_id}

One item. `item_id` must be an integer.

**Authentication:** required
**Success:** `200` (the item response)

**Errors:**
- `401`.
- `404` `{"detail": "Item not found"}`: the item doesn't exist or belongs to another user.
- **Non-numeric ids:** `GET /items/abc` returns `405`, because the path only matches the `PUT`/`DELETE` routes.

### PUT /items/{item_id}

Update an item. The body is the full item ([Item fields](#item-fields)), validated exactly like `POST /items`.
- If validation fails, nothing is changed.
- Omitting `notes` or sending `null` keeps the existing notes.
- The image, status and owner are never changed by `PUT`.

**Authentication:** required
**Success:** `200` (the updated item response)

```json request
{"name": "White Oxford", "category": "TOP", "primary_color": "white", "formality": 6, "warmth": 4}
```

**Errors:** `401`; `404` not found or another user's item; `422` invalid body.

### DELETE /items/{item_id}

Delete an item.

**Authentication:** required
**Success:** `204` (no body)

**Side effects**, all in one transaction:
- The item's image file is deleted, after the transaction commits.
- The item is removed from every saved outfit that contains it.
- **Saved outfits left with no items are deleted.**

See [Saved outfits and item deletion](#saved-outfits-and-item-deletion). Clients should reload their saved outfits afterwards.

**Errors:** `401`; `404` `{"detail": "Item not found"}`.

### POST /items/{item_id}/clean

Mark the item `CLEAN`. Clean items are used in outfit generation.

**Authentication:** required
**Success:** `200` (the item response)

**Errors:** `401`; `404`.

### POST /items/{item_id}/dirty

Mark the item `DIRTY`. Dirty items are left out of outfit generation.

**Authentication:** required
**Success:** `200` (the item response)

**Errors:** `401`; `404`.

### POST /items/laundry/reset

Mark **all** the caller's items `CLEAN`.

**Authentication:** required
**Success:** `200`

```json response
{"message": "All items set to CLEAN"}
```

**Errors:** `401`.

## Wardrobe images

Clothing photos are uploaded to the API and stored on the server. **They're private: downloading one needs the owner's token.**
- Another user's item returns `404`.
- Every item response includes `image_uri`, a relative URL, or `null` if the item has no image.

How images are validated, stored and backed up is in the README: [How images are stored](../README.md#how-images-are-stored).

### POST /items/{item_id}/image

Upload an image for an item, replacing any existing one.
- The request is `multipart/form-data` with one form field, `file`.
- The file must really be a JPEG, PNG or WebP image. Its type comes from the content, not the filename or `Content-Type`.
- The size limit is `MAX_IMAGE_UPLOAD_BYTES`, 5 MiB by default.
- The server applies the EXIF orientation, removes metadata (including GPS), downscales images over 2048 px, and stores the file under a random name.

**Authentication:** required
**Success:** `200`

```json response
{"item_id": 1, "image_uri": "/items/1/image?v=57a508c1"}
```

The `v` parameter changes every time the image is replaced, so cached copies never go stale. Use `image_uri` exactly as returned.

**Errors:**

| Status | `detail` |
| --- | --- |
| `401` | see [Authentication](#authentication) |
| `404` | `"Item not found"` |
| `409` | `"The image was changed by another request. Please retry."` (concurrent uploads to the same item) |
| `413` | `"Image is too large. The maximum upload size is <n> bytes."`, or the image dimensions are too large (over 50 megapixels) |
| `415` | `"The file is not a valid JPEG, PNG or WebP image."` |
| `422` | no `file` field |

Of these, `415` and `422` were reproduced against a running server. `401`, `404`, `409` and `413` are taken from the source code (`backend/auth.py`, `backend/routes_items.py`, `backend/images.py`) and covered by automated tests (`tests/test_auth_security.py`, `tests/test_images.py`). They weren't reproduced against a running server for this endpoint.

### GET /items/{item_id}/image

Download an item's image.

**Authentication:** required
**Success:** `200`, with the image bytes as `image/jpeg`, `image/png` or `image/webp`

- **Response headers:** `ETag` and `Cache-Control: private, max-age=86400`.
- **Revalidating:** send the `ETag` back as `If-None-Match`. If the image hasn't changed, the response is `304` with no body.

**Errors:** `401`; `404` `{"detail": "Item not found"}` or `{"detail": "Image not found"}`, when the item has no image or its file is missing.

### DELETE /items/{item_id}/image

Remove an item's image. The item itself is kept, and its `image_uri` becomes `null`.

**Authentication:** required
**Success:** `204` (no body)

**Errors:** `401`; `404` `"Item not found"` or `"Image not found"` (the item has no image).

## Outfit generation

### GET /items/outfits

Recommend up to 10 outfits from the caller's own wardrobe. No parameters.

**Authentication:** required
**Success:** `200` (array, best first; `[]` when no outfit can be made)

**How outfits are built:**
- Every outfit is exactly one `TOP`, one `BOTTOM` and one `SHOES` item. **`OUTERWEAR` is never used.**
- Only the caller's `CLEAN` items are used. New items are clean. Dirty items come back after [`POST /items/{item_id}/clean`](#post-itemsitem_idclean) or [`POST /items/laundry/reset`](#post-itemslaundryreset).
- Category and status are compared ignoring case and surrounding spaces, so items saved before validation existed (e.g. category `shoes`) are included.
- Every combination is scored by `backend/scoring.py`: color harmony, pattern harmony, formality alignment and recency.
  - **Recency currently has no effect:** nothing sets `last_worn_at`.
  - `warmth` and `waterproof` aren't scored.
  - An item with no stored formality is scored as `5`. Its stored value isn't changed.

```json response
[{"score": 60.0, "item_ids": [1, 2, 3], "items": [{"id": 1, "name": "White Oxford", "category": "TOP", "primary_color": "white", "color_hex": "#FFFFFF", "pattern": "SOLID", "image_uri": "/items/1/image?v=57a508c1"}, {"id": 2, "name": "Black Jeans", "category": "BOTTOM", "primary_color": "black", "color_hex": "#000000", "pattern": "SOLID", "image_uri": null}, {"id": 3, "name": "Brown Boots", "category": "SHOES", "primary_color": "brown", "color_hex": "#8B4513", "pattern": "SOLID", "image_uri": null}], "top": "White Oxford", "bottom": "Black Jeans", "shoes": "Brown Boots", "top_id": 1, "bottom_id": 2, "shoes_id": 3}]
```

| Field | Meaning |
| --- | --- |
| `score` | Raw total from the scoring engine. Higher is better. **A ranking value, not a percentage or a rating out of 10**, and it can be negative. Compare it only with other scores |
| `item_ids` | The three item ids, **always in TOP, BOTTOM, SHOES order**. Send them unchanged to [`POST /outfits`](#post-outfits) to save the outfit |
| `items` | The same three items in the same order. **Position 0 is the top, 1 the bottom, 2 the shoes: use the position, not `category`.** `category`, `primary_color` and `pattern` are returned as stored, so older items may have values like `top` or `Shoes` |
| `items[].color_hex` | The resolved `#RRGGBB` of `primary_color`, or `null` if it isn't recognized (see [Colors](#colors)) |
| `items[].pattern`, `items[].image_uri` | Can be `null` |
| `top`, `bottom`, `shoes`, `top_id`, `bottom_id`, `shoes_id` | Item names and ids, kept from the earlier response format for compatibility |

- **Ordering:** `score` descending, then `top_id`, `bottom_id`, `shoes_id` ascending. The same wardrobe always gives the same list in the same order.
- **Limit:** at most 10 outfits, or fewer if there are fewer combinations.
- **Empty result:** `200 []` when the caller has no clean `TOP`, `BOTTOM` or `SHOES` item, including an empty wardrobe. It's never an error.
- **Images:** `image_uri` values need the token to download. Storage keys and file paths are never returned.
- **Efficiency:** the whole response comes from one database query.

**Errors:** `401`.

#### Colors

`primary_color` is stored exactly as sent. For scoring and `color_hex` it's resolved by `backend/colors.py`:

- **Hex:** `#RGB` or `#RRGGBB`, any case. Returned as upper-case `#RRGGBB` (`#abc` becomes `#AABBCC`). Six hex digits without `#` (`2F6FED`) are also accepted.
- **Names**, in any case. Surrounding or repeated spaces are ignored, `-` and `_` count as spaces, and "grey" is read as "gray", so "Light-Grey" means light gray.

| Group | Names (hex) |
| --- | --- |
| Neutrals | black `#000000`, white `#FFFFFF`, off white `#FAF9F6`, ivory `#FFFFF0`, cream `#FFFDD0`, beige `#F5F5DC`, tan `#D2B48C`, camel `#C19A6B`, khaki `#C3B091`, brown `#8B4513`, dark brown `#5C4033`, gray `#808080`, light gray `#D3D3D3`, dark gray `#404040`, charcoal `#36454F`, silver `#C0C0C0` |
| Blues | navy `#000080`, blue `#0000FF`, light blue `#ADD8E6`, sky blue `#87CEEB`, royal blue `#4169E1`, denim `#1560BD`, teal `#008080`, turquoise `#40E0D0` |
| Greens | green `#008000`, dark green `#006400`, olive `#808000`, mint `#98FF98`, lime `#32CD32` |
| Yellows and oranges | yellow `#FFFF00`, mustard `#FFDB58`, gold `#FFD700`, orange `#FFA500`, rust `#B7410E`, coral `#FF7F50` |
| Reds and pinks | red `#FF0000`, burgundy `#800020`, maroon `#800000`, pink `#FFC0CB`, hot pink `#FF69B4` |
| Purples | purple `#800080`, lavender `#E6E6FA` |
| Aliases | offwhite → off white, navy blue → navy, baby blue → light blue, wine → burgundy, fuchsia → hot pink |

Anything else, such as an unlisted name like "mauve", a typo, or malformed hex like `#12345`, **isn't guessed**. It scores as neutral gray and has `color_hex: null`. Stored values are never rewritten.

#### Performance

Every clean TOP × BOTTOM × SHOES combination is scored, so the time grows with the product of the three counts. Only the best 10 are kept.

Scoring time measured on a development machine:

| Clean tops × bottoms × shoes | Combinations | Time |
| --- | --- | --- |
| 10 × 10 × 5 | 500 | ~3 ms |
| 30 × 30 × 15 | 13,500 | ~72 ms |
| 60 × 60 × 30 | 108,000 | ~0.6 s |
| 100 × 100 × 50 | 500,000 | ~2.8 s |

Production runs a single API worker on a 1-vCPU Droplet, so a very large wardrobe can delay other requests.

## Saved outfits

A saved outfit is a name plus an ordered list of the caller's items.

### POST /outfits

Save an outfit, for example one returned by [outfit generation](#get-itemsoutfits).

**Authentication:** required
**Success:** `201`

```json request
{"outfit_name": "  Casual Friday ", "item_ids": [1, 2, 3]}
```

```json response
{"id": 1, "outfit_name": "Casual Friday", "item_ids": [1, 2, 3], "created_at": "2026-11-26T23:11:01.009121"}
```

- **Name:** `outfit_name` is trimmed; 1–255 characters.
- **Items:** `item_ids` needs at least one id, no duplicates, and only the caller's items. Their order is kept.

**Errors:**
- `400` `"Duplicate item IDs are not allowed"`.
- `400` `"outfit_name is required"`: a whitespace-only name.
- `404` `"One or more items were not found"`: an unknown id, or another user's item.
- `422` empty name or empty `item_ids`.
- `401`.

The requested items are locked (`FOR KEY SHARE` on PostgreSQL) until the outfit is saved. An item deletion running at the same time either finishes first, and then this returns `404`, or waits until the outfit is saved. Other outfit creations using the same items aren't blocked.

### GET /outfits

List the caller's saved outfits, newest first. The list is read in one statement, so it always reflects one consistent state, even while items are being deleted.

**Authentication:** required
**Success:** `200`

```json response
[{"id": 1, "outfit_name": "Casual Friday", "item_ids": [1, 2, 3], "created_at": "2026-11-26T23:11:01.009121"}]
```

**Errors:** `401`.

### GET /outfits/{outfit_id}

One saved outfit with its full item responses, in the saved order. The outfit, its links and its items are read in one statement, so `item_ids` and `items` always match.

**Authentication:** required
**Success:** `200`

```json response
{"id": 1, "outfit_name": "Casual Friday", "item_ids": [1, 2], "created_at": "2026-11-26T23:11:01.009121", "items": [{"id": 1, "user_id": 1, "name": "White Oxford", "category": "TOP", "primary_color": "white", "pattern": "SOLID", "formality": 6, "warmth": 4, "waterproof": false, "status": "CLEAN", "last_worn_at": null, "created_at": "2026-11-26T23:11:00.789061", "image_uri": "/items/1/image?v=57a508c1", "notes": "favorite"}, {"id": 2, "user_id": 1, "name": "Black Jeans", "category": "BOTTOM", "primary_color": "black", "pattern": "SOLID", "formality": 4, "warmth": 5, "waterproof": false, "status": "CLEAN", "last_worn_at": null, "created_at": "2026-11-26T23:11:00.796587", "image_uri": null, "notes": null}]}
```

**Errors:** `401`; `404` `{"detail": "Outfit not found"}`, when the outfit doesn't exist or belongs to another user.

### PATCH /outfits/{outfit_id}

Rename a saved outfit. Its items can't be changed. To change them, save a new outfit.

**Authentication:** required
**Success:** `200`

```json request
{"outfit_name": "Weekend"}
```

```json response
{"id": 1, "outfit_name": "Weekend", "item_ids": [1, 2, 3], "created_at": "2026-11-26T23:11:01.009121"}
```

**Errors:** `400` `"outfit_name is required"` (whitespace only); `404` `"Outfit not found"`; `422` empty name; `401`.

### DELETE /outfits/{outfit_id}

Delete a saved outfit. The wardrobe items aren't affected.

**Authentication:** required
**Success:** `204` (no body)

**Errors:** `401`; `404` `"Outfit not found"`.

### Saved outfits and item deletion

Deleting a wardrobe item ([`DELETE /items/{item_id}`](#delete-itemsitem_id)) updates the saved outfits that contain it:

- The item is removed from every saved outfit that contains it.
- The other items in those outfits are kept, in their original order.
- **A saved outfit left with no items is deleted automatically.** After that, `GET`, `PATCH` and `DELETE /outfits/{outfit_id}` return `404` for it, and `GET /outfits` no longer lists it. The item deletion still returns `204` without listing the removed outfits, so clients should reload their outfit list.
- Outfits that don't contain the item, other items and other users' data aren't changed.

All of this happens in the item deletion's transaction: if any step fails, nothing changes, and the image file is only deleted after the commit.

**Overlapping requests (PostgreSQL).**
- The item deletion locks the item, then the affected outfits in ascending id order, before removing any links.
- `DELETE` and `PATCH /outfits/{outfit_id}` lock their outfit first.
- `PATCH` and `POST /outfits` build their response before committing.

These cases are protected, and each one is tested in `tests/test_outfit_integrity.py`:

| Overlapping requests | Result |
| --- | --- |
| Two item deletions that empty the same outfit | Run one after the other; the outfit is deleted, not left empty |
| `DELETE /outfits/{outfit_id}` after an item deletion removed that outfit | Waits, then `404` |
| Item deletion while `DELETE /outfits/{outfit_id}` holds the outfit | Waits; both `204`, no deadlock |
| `PATCH /outfits/{outfit_id}` after an item deletion removed that outfit | Waits, then `404` |
| Item deletion while `PATCH /outfits/{outfit_id}` holds the outfit | `PATCH` returns `200` with the outfit as committed; the deletion then removes the item and, if it's empty, the outfit |
| `POST /outfits` commits, then an item deletion empties the new outfit | `POST` returns `201` with the outfit as committed; the deletion removes the new outfit |
| Item deletion holds the item, then `POST /outfits` with that item | `POST` waits, then returns `404 "One or more items were not found"`; nothing is saved |
| Two `POST /outfits` sharing items | Neither blocks the other; both `201` |
| Overlapping outfit creations plus a deletion of a shared item | All finish without deadlock; the deleted item is removed from the saved outfits |
| `GET /outfits` or `GET /outfits/{outfit_id}` while an item deletion commits | The response shows the state before or after the deletion, never a mix |

Other combinations aren't specifically covered.

## Android integration

These are the contract details the Android app relies on. They're also in the FE-04 hand-off: [#22 comment](https://github.com/abustamante23/Fitch/issues/22#issuecomment-7200740068).

### Requirements for the Android app

- **Base URL:** production is `https://api.fitch.live`. The app reads it from `BuildConfig.BASE_URL`, set in `app/build.gradle.kts` (default `https://api.fitch.live/`).
- **Authentication:** send `Authorization: Bearer <token>` on every request except register and login. On `401`, log in again: there's no refresh token.
- **`image_uri` is a relative URL.** Resolve it against the base URL (`/items/1/image?v=57a508c1` becomes `https://api.fitch.live/items/1/image?v=57a508c1`). Load it **with the bearer token**, for example Glide with an OkHttp client that adds the header. It isn't a device file path, so `BitmapFactory.decodeFile` won't work. Treat it as opaque and use it exactly as returned.
- **Adding a photo:** `image_uri` is set only by the server; a value sent in `POST /items` or `PUT /items/{item_id}` is ignored. To add a photo to a new item, call `POST /items`, then `POST /items/{item_id}/image` with the returned `id`. If the upload fails, retry only the upload. Editing an item without choosing a new photo needs no image request.
- **Status codes:** `POST /items` returns `201` and `DELETE /items/{item_id}` returns `204` with no body. Retrofit's `isSuccessful()` covers both.

### Outfit recommendations in the app

- **Use backend recommendations** from [`GET /items/outfits`](#get-itemsoutfits). Don't pick items randomly on the device.
- **Show `outfits[0]` first.** "Regenerate" should step to the next recommendation in the list. The same wardrobe always returns the same list, so requesting it again just repeats it. When the list runs out, wrap around or say there are no more.
- **"Regenerate Selected"** can't be supported faithfully, because the backend scores whole outfits. Disable it, or jump to the next recommendation that keeps the unselected items.
- **Request a new list** after the wardrobe changes: items added, edited or deleted, marked clean or dirty, or a laundry reset.
- **Identify top, bottom and shoes by position** in `items`/`item_ids` (0, 1, 2), not by `category`, which may be lowercase for older items.
- **Item `status` and `created_at` can be `null`** for older rows. This is compatible with the current app: they're `String` fields in `ClothingItem`, and the app doesn't read them. `formality`, `warmth` and `waterproof` always have values, so the app's `int`/`boolean` fields never see `null`.
- **Nullable fields:** `color_hex` (draw a swatch only when it isn't `null`; otherwise show `primary_color` as text), `pattern` and `image_uri`.
- **Saving:** send the recommendation's `item_ids` unchanged to [`POST /outfits`](#post-outfits).
- **Categories:** generation always uses one TOP, one BOTTOM and one SHOES item, and never OUTERWEAR. The "Included categories" checkboxes can't be honored, so remove them or replace them with an explanation.
- **An empty list** (`[]`) means the user lacks a clean top, bottom or pair of shoes. Use the wardrobe list the screen already has to say which.
- **After deleting an item**, reload saved outfits: some may have changed or been deleted (FE-10, #28).

## End-to-end walkthrough

A complete session with `curl` against a **local, disposable** database. It runs in bash: Git Bash on Windows, or any Linux/macOS shell. In Windows PowerShell, `curl` is a different command, so use Git Bash.

The JSON parsing uses `python`, which the backend needs anyway. Start the API first (README: [Quickstart](../README.md#quickstart)), then run the block. Set `BASE` to target another server. **Never run this against production**: it creates and deletes data. Production smoke tests are described in the README ([Production smoke test](../README.md#production-smoke-test)).

```bash
# walkthrough
set -euo pipefail
BASE="${BASE:-http://127.0.0.1:8000}"
EMAIL="walkthrough-$(date +%s)@example.com"   # a new disposable account each run
PASSWORD="Walkthrough123!"
json() { python -c "import json,sys; print(json.load(sys.stdin)$1)"; }

# 1. Register and 2. log in
curl -sf -X POST "$BASE/auth/register" -H "Content-Type: application/json" \
  -d "{\"email\": \"$EMAIL\", \"display_name\": \"Walkthrough\", \"password\": \"$PASSWORD\"}"; echo
TOKEN=$(curl -sf -X POST "$BASE/auth/login" -H "Content-Type: application/json" \
  -d "{\"email\": \"$EMAIL\", \"password\": \"$PASSWORD\"}" | json "['access_token']")

# 3. Reuse the token on every request
AUTH="Authorization: Bearer $TOKEN"
curl -sf "$BASE/auth/me" -H "$AUTH"; echo

# 4-6. Create one TOP, one BOTTOM and one SHOES item (all three are needed for generation)
TOP=$(curl -sf -X POST "$BASE/items" -H "$AUTH" -H "Content-Type: application/json" \
  -d '{"name": "White Tee", "category": "TOP", "primary_color": "White"}' | json "['id']")
BOTTOM=$(curl -sf -X POST "$BASE/items" -H "$AUTH" -H "Content-Type: application/json" \
  -d '{"name": "Black Jeans", "category": "BOTTOM", "primary_color": "black", "formality": 4}' | json "['id']")
SHOES=$(curl -sf -X POST "$BASE/items" -H "$AUTH" -H "Content-Type: application/json" \
  -d '{"name": "Brown Boots", "category": "SHOES", "primary_color": "brown"}' | json "['id']")
echo "items: $TOP $BOTTOM $SHOES"

# 7. Upload a photo for the top (creates a small test JPEG; use any real photo instead)
python -c "from PIL import Image; Image.new('RGB', (64, 48), (200, 30, 30)).save('walkthrough.jpg')"
IMAGE_URI=$(curl -sf -X POST "$BASE/items/$TOP/image" -H "$AUTH" -F "file=@walkthrough.jpg" | json "['image_uri']")
echo "image_uri: $IMAGE_URI"

# 8. Download it: the token is required (without it: 401)
curl -sf "$BASE$IMAGE_URI" -H "$AUTH" -o downloaded.jpg -w "image: %{http_code} %{content_type}\n"
curl -s -o /dev/null -w "image without token: %{http_code}\n" "$BASE$IMAGE_URI"

# 9. Generate recommendations, then 10. save the best one with its item_ids
curl -sf "$BASE/items/outfits" -H "$AUTH" > outfits.json
ITEM_IDS=$(json "[0]['item_ids']" < outfits.json)
echo "best recommendation: $ITEM_IDS"
OUTFIT=$(curl -sf -X POST "$BASE/outfits" -H "$AUTH" -H "Content-Type: application/json" \
  -d "{\"outfit_name\": \"Walkthrough look\", \"item_ids\": $ITEM_IDS}" | json "['id']")

# 11. Read it back, and 12. rename it
curl -sf "$BASE/outfits/$OUTFIT" -H "$AUTH" | json "['item_ids']"
curl -sf -X PATCH "$BASE/outfits/$OUTFIT" -H "$AUTH" -H "Content-Type: application/json" \
  -d '{"outfit_name": "Renamed look"}' | json "['outfit_name']"

# 13. Clean up: delete the outfit and the items (this also deletes the image file)
curl -sf -X DELETE "$BASE/outfits/$OUTFIT" -H "$AUTH" -w "delete outfit: %{http_code}\n"
for ITEM in $TOP $BOTTOM $SHOES; do
  curl -sf -X DELETE "$BASE/items/$ITEM" -H "$AUTH" -w "delete item $ITEM: %{http_code}\n"
done
rm -f walkthrough.jpg downloaded.jpg outfits.json
```

There's no endpoint to delete a user account. The disposable account stays in the local database, so remove that database (`Fitch.db`, or the local PostgreSQL database) when you're done.

## Known limitations

API behavior that's known and tracked. The full backend list is in the README ([Known limitations](../README.md#known-limitations)).

- **Nullable item fields:** `status` and `created_at` can be `null` for older rows (see [Item fields](#item-fields)).
- **Generation:**
  - Recency has no effect (`last_worn_at` is never set).
  - OUTERWEAR, `warmth` and `waterproof` aren't used.
  - Large wardrobes are slow (see [Performance](#performance)).
- **No account deletion or token refresh endpoints.**
