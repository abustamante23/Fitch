# Fitch (Digital Wardrobe): Android Frontend Audit Report

> **Historical snapshot (November 16, 2026).** This report records the Android app as it was at `c6c6fdf` and is kept unchanged as a development record. Many gaps it lists were fixed afterwards. For the current state, see [frontend-final-validation.md](frontend-final-validation.md), the [README](../README.md) and the [API reference](api.md).

**Issue:** #16 — Issue 0: Audit Android Frontend Implementation and Generate Progress Report
**Audit date:** November 16, 2026
**Deadline:** December 1, 2026

## Audit scope and method

| Item | Detail |
| --- | --- |
| Code audited | `origin/main` at `c6c6fdf` (Merge PR #3, Oct 31 2026) |
| Other branches checked | `origin/frontend` (`c5a2663`) and `origin/userAuthLogic` (`aec29db`) are fully merged into `main`. `origin/updateBackend` has 2 unmerged commits (`4d4ebd1`, `d4ba771`), but they only touch backend, Alembic, README and `.env.example`, so no frontend code lives outside `main`. |
| Local uncommitted work | The local `userAuthLogic` checkout is behind `main`. Its uncommitted changes are line-ending (CRLF) differences and Gradle cache binaries only. With whitespace ignored, there are no content changes to any source file. |
| Methods | Static inspection of every file under `app/`, plus a real Gradle build, unit tests and Android Lint (see §9). |
| Not performed | No emulator or device run, so no instrumentation tests and no manual UI walkthrough. **All runtime behavior below is inferred from code unless it is marked *Verified*.** |

Evidence labels used throughout:
- **Verified**: confirmed by running a tool (build, test, lint).
- **Static**: confirmed by reading code and configuration; the conclusion follows directly from the code.
- **Inferred / Unverified**: likely behavior that needs a device run to confirm.

Paths are relative to the repo root. `…/fitch/` stands for `app/src/main/java/com/example/fitch/`.

---

## Section 1: Executive Summary

**Estimated frontend completion: about 70% (±10%).**

The app has every screen the MVP needs: login, register, wardrobe, add/edit item, generate outfit and saved outfits. Each screen talks to the real FastAPI backend through Retrofit, with no mock or hardcoded data. The debug APK **builds successfully** (*Verified*). However, several core workflows have defects that a demo would expose:

**Major completed features**
- Login and registration with field validation, JWT storage and logout.
- Wardrobe list with search and category filter, backed by `GET /items`.
- Add item with camera or gallery photo, category/pattern/formality/warmth/waterproof inputs and validation, backed by `POST /items`.
- Delete item with a confirmation dialog (`DELETE /items/{id}`).
- Outfit generation by category, with "regenerate all" and "regenerate selected".
- Saving outfits (`POST /outfits`), listing saved outfits (`GET /outfits`) and deleting them (`DELETE /outfits/{id}`).

**Major incomplete or broken features**
1. **Clothing images are never persisted** (*Static*). The client sends the image under the JSON key `imageUri`, but the backend field is `image_uri`. Every item therefore comes back without an image and shows a placeholder icon. Even if the names matched, the value is a path into the app's **cache** directory, which the OS can clear.
2. **Editing an item is effectively blocked** (*Static*). The edit form requires a photo, but no existing image is ever passed to it, so "Save Changes" always fails validation unless the user picks a new photo.
3. **Landscape support is weak** (*Static / Unverified*). There are no `layout-land` resources, and login, register and the generated-outfit result screens can't scroll. Add Item loses an in-progress photo when the screen rotates, and there are no ViewModels.
4. **Navigation back stack is wrong** (*Static / Inferred*). Login is never removed from the back stack, so Back from the wardrobe returns to Login, which immediately redirects back to the wardrobe. Logout leaves authenticated screens on the stack.
5. **No loading indicators or empty states** on any screen (*Static*; there is no `ProgressBar` anywhere in `app/src/main`).
6. **Outfit generation is a random pick on the client.** It does not use the backend scoring engine (`GET /items/outfits`). This still meets the MVP wording, "generate outfits using clothing items in the wardrobe".

**Primary blockers**
- The base URL is hardcoded to `http://127.0.0.1:8000/` (`…/fitch/ApiClient.java:13`). On an emulator that address is the emulator itself. It only works with `adb reverse tcp:8000 tcp:8000`, and the README doesn't document that (*Inferred*).
- `minSdk = 36` (`app/build.gradle.kts:13`), so the app only installs on Android 16+ devices or emulators.
- Backend: deleting an item that is part of a saved outfit **succeeds**, but it silently removes the item from those outfits, which can leave a saved outfit with zero items. *(Corrected Nov 16, 2026: this originally said the delete would fail on the foreign key. Testing on PostgreSQL in the backend audit showed the ORM cascade on `ClothingItem.outfit_items` (`backend/models.py:44`) removes the outfit links first. See `docs/backend-status.md` §7 D1.)*

**Readiness for December 1:** **at risk, but achievable with reduced scope.** About 10 hours of P0 work remain, against roughly 13–14 available developer-hours (Nov 16–30). P0 plus the cheapest P1 items fit. The full P1 list (about 19–20 h with P0) does not. See §8.

### How the completion estimate was calculated

Each row of the Feature Completion Matrix (§3) was scored by how much of its *working behavior* exists, not by whether the screen or file exists. Core MVP features (wardrobe list, add, edit, delete, image handling, outfit generation, saved outfits) have weight 2. Supporting features (auth, navigation, orientation, integration, validation, error handling) have weight 1.

- Core: (80 + 75 + 50 + 85 + 35 + 75 + 70) × 2 = 940
- Supporting: 90 + 85 + 65 + 85 + 40 + 75 + 75 + 55 = 570
- Total: 1510 ÷ 22 weight units = **68.6%, rounded to about 70%**

The ±10% reflects that no runtime testing was done. A device run could reveal more defects, which would lower the score, or confirm that inferred behaviors work.

---

## Section 2: Frontend Architecture

| Aspect | Finding |
| --- | --- |
| Language | **Java** (all 20 source files are `.java`; there is no Kotlin source). Gradle build scripts use Kotlin DSL (`*.gradle.kts`). |
| UI toolkit | XML layouts with the View system. No Jetpack Compose. |
| Architecture | Single Activity with Fragments. Each Fragment handles its own UI, validation and networking directly; there are no ViewModels, repositories or dependency injection. This is close to a "fat fragment" style. |
| Navigation | Jetpack Navigation Component: `NavHostFragment` in `activity_main.xml`, graph in `res/navigation/nav_graph.xml` (6 destinations, **no `<action>`s, no `popUpTo`**). `BottomNavigationView` is wired with `NavigationUI.setupWithNavController` (`MainActivity.java:41`) and hidden on login/register (`MainActivity.java:43-49`). |
| Networking | Retrofit 2.9.0, Gson converter and OkHttp logging interceptor 4.12.0 (`app/build.gradle.kts:45-47`). A singleton is built in `ApiClient.java`, and endpoints are declared in `ApiService.java`. All calls use `enqueue` callbacks. |
| Auth / session | `AuthManager.java` stores the JWT in private `SharedPreferences` (`FitchAuth` / `jwt_token`). An OkHttp interceptor adds `Authorization: Bearer <token>` to every request (`ApiClient.java:26-37`). |
| State management | Fragment fields only. `onSaveInstanceState` is used only in `FragGenerate.java:47-68`. No ViewModel, LiveData or Room. |
| Persistence | Server-side (PostgreSQL through FastAPI) for users, items and outfits. Client-side: JWT in SharedPreferences and image files in `cacheDir`. |
| Build config | AGP 9.4.1, Gradle 9.6.0, compileSdk/targetSdk 37, **minSdk 36**, Java 11 source level. AndroidX: appcompat, material, constraintlayout, fragment, navigation. RecyclerView and CardView come in transitively through Material. |
| Permissions | `INTERNET`, `CAMERA`, `READ_EXTERNAL_STORAGE` (lint `ScopedStorage`: this permission has no effect on API 33+). `usesCleartextTraffic="true"`. `FileProvider` for camera output (`res/xml/file_paths.xml` → `cache-path`). |

### Source directories

```
app/src/main/java/com/example/fitch/
  MainActivity.java          host activity, bottom nav wiring
  FragLogin.java             login screen
  FragRegister.java          registration screen
  FragWardrobe.java          wardrobe grid, search, filter, logout
  AdaptWardrobe.java         RecyclerView adapter for wardrobe cards
  FragAddItem.java           add / edit item form, camera / gallery
  FragGenerate.java          outfit generation input + result (two views in one fragment)
  FragOutfits.java           saved outfits list
  AdaptOutfits.java          RecyclerView adapter for outfit cards
  ApiClient.java             Retrofit/OkHttp singleton + auth interceptor
  ApiService.java            REST endpoint interface
  AuthManager.java           JWT storage (SharedPreferences)
  ClothingItem.java, OutfitCreate.java, OutfitRead.java,
  TokenResponse.java, UserCreate.java, UserLogin.java, UserPublic.java   DTOs
app/src/main/res/layout/     11 layouts (activity_main, 7 fragment layouts, 3 card items)
app/src/main/res/navigation/nav_graph.xml
app/src/main/res/menu/bottom_nav_menu.xml
```

### Unused, placeholder or housekeeping items
- `ApiService.getMe()` (`ApiService.java:20-21`) is declared but never called. `UserPublic` is only used as the register response.
- `ClothingItem.created_at` is never read. `ClothingItem.imageUri` doesn't match the backend field name (see §5).
- `FragAddItem.java:169` reads the argument `item_image_uri`, which no caller ever sets.
- Lint reports 3 unused resources (`camera_icon_round.webp`, 2 colors in `colors.xml`).
- `local.properties` is **committed** and contains a teammate's Windows SDK path. Other machines must edit it locally to build (the file's own header says it must not be in version control). Build outputs (`build/reports/…`) and IDE/Gradle caches (`.idea/`, `.gradle/`; 80 tracked files in total) are also committed.
- `values/themes.xml` and `values-night/themes.xml` are untouched template stubs, and `strings.xml` holds only 4 strings (lint: 61 `HardcodedText` warnings).

---

## Section 3: Feature Completion Matrix

| Feature | Status | Completion % | Evidence | Remaining Work |
| --- | --- | --- | --- | --- |
| Login screen | Complete | 90 | `FragLogin.handleLogin()` (`FragLogin.java:65-114`) checks for empty fields, calls `POST /auth/login`, saves the token and navigates. An existing token skips login (`FragLogin.java:53-63`). | No loading indicator, and the button can be double-tapped. Every non-2xx response, including 5xx, is shown as "Invalid email or password" (`:103`). Back-stack fix (see Navigation). |
| Registration screen | Partial | 85 | `FragRegister.handleRegister()` (`FragRegister.java:57-176`) checks required fields, email format, password ≥ 8 characters and matching confirmation, then calls `POST /auth/register` and logs in automatically. | Server errors show the **raw JSON body** in the email field (`:157-166`), e.g. `{"detail":"Email already registered"}`. Needs a loading state. |
| Wardrobe list | Partial | 80 | `FragWardrobe` grid (`FragWardrobe.java:47-80`), `GET /items` (`:138-178`), search and chip filter (`:101-127`, `filterClothes()` `:200-212`), 401 → login (`:155-159`), logout (`:87-91`). | No empty state, no loading state. Item images never display (see image handling). Fetches twice on first show (`:94` and `onResume` `:133-136`). |
| Add wardrobe item | Partial | 75 | `FragAddItem` form (`FragAddItem.java:66-180`), validation (`:260-280`), `POST /items` (`:333-361`). | The item is created, but its image is lost (the `imageUri`/`image_uri` mismatch). No loading state or double-submit guard. Unsaved photo is lost on rotation. |
| Edit wardrobe item | Partial | 50 | Edit button → `FragWardrobe.onEditClick` (`FragWardrobe.java:51-65`) bundles the fields, and `FragAddItem` pre-fills them and calls `PUT /items/{id}` (`FragAddItem.java:131-179`, `:300-331`). | **Blocked:** an image is required (`:263-265`), but no image is ever passed in (the bundle has no `item_image_uri`, and the backend returns none), so Save always fails unless the user picks a new photo. The header still says "Add Item" (`frag_add_item.xml:31`). |
| Delete wardrobe item | Partial | 85 | Confirmation dialog (`FragWardrobe.java:67-78`), `DELETE /items/{id}` and refresh (`:180-198`). | Deleting an item used in saved outfits succeeds but silently removes it from them, and outfits can be left empty (backend behavior, see §9 and `docs/backend-status.md` D1). No 401 handling on this call. |
| Clothing image handling | Partial | 35 | Camera via `FileProvider` and runtime permission (`FragAddItem.java:182-228`, `:366-387`), gallery picker (`:201-216`, `:389-397`), preview, compressed JPEG written to `cacheDir` (`:283-293`), display through `BitmapFactory.decodeFile` (`AdaptWardrobe.java:39-44`). | **Not persisted:** the field-name mismatch (`ClothingItem.java:16` vs `backend/schemas.py:15`). Images live in `cacheDir`, which the OS can clear, and the path only works on the same device. Full-resolution decoding runs on the UI thread. `photoUri` is lost on rotation. |
| Outfit generation | Partial | 75 | `FragGenerate` category checkboxes → `GET /items` → one random item per category (`FragGenerate.java:135-195`). Regenerate all/selected (`:221-313`). State survives rotation (`:47-68`). | Random pick on the client. The backend scoring engine `GET /items/outfits` is unused, and item `status` (CLEAN/DIRTY) is ignored. With the default all-4-checked, generation fails if *any* category is empty (`:153-156`). The result view is swapped in-place, so system Back exits the tab instead of returning to the input view. No 401 handling. |
| Saved outfits | Partial | 70 | Save dialog → `POST /outfits` (`FragGenerate.java:316-358`). `FragOutfits` lists them through `GET /outfits`, mapping item names via `GET /items` (`FragOutfits.java:62-124`). Delete with confirmation (`:41-48`, `:126-144`). | No empty state, no outfit detail view and no item images on outfit cards (text only, `AdaptOutfits.java:72-88`). No rename (backend `PATCH /outfits/{id}` exists). |
| Navigation | Partial | 65 | 6 destinations in `nav_graph.xml`, bottom nav for the 3 main tabs, bottom nav hidden on auth screens (`MainActivity.java:43-49`). | Login stays on the back stack after login/register (`FragLogin.java:100`, `FragRegister.java:140`), so Back loops to login and is redirected again (*Inferred*). Logout doesn't clear the stack (`FragWardrobe.java:90`). Bottom-nav "pop to start destination" pops to **login** (*Inferred*). |
| Portrait support | Complete (Unverified) | 85 | All layouts are designed for portrait. Add Item and Generate are wrapped in a `ScrollView`. | Needs a device check. Login/register don't scroll, which could clip on small screens when the keyboard is open. |
| Landscape support | Partial (Unverified) | 40 | No `layout-land/` directory. No `configChanges` in the manifest, so Android recreates the Activity on rotation. Only `FragGenerate` saves state. | Login, register and the generated-outfit result have fixed-height, non-scrolling layouts (`frag_login.xml`, `frag_register.xml`, `frag_generated_outfit.xml`), so clipping is likely. Add Item loses `capturedBitmap`/`photoUri` on rotation. Needs a device test in both orientations. |
| Backend API integration | Partial | 75 | 10 endpoints are wired (§5). All data is real and nothing is mocked. The JWT interceptor is applied globally. | Base URL hardcoded to `127.0.0.1`. `imageUri` field mismatch. Scoring endpoint unused. `HttpLoggingInterceptor.Level.BODY` logs passwords and tokens to logcat (`ApiClient.java:23-24`). |
| Input validation | Partial | 75 | Login: required fields. Register: required fields, email format, password length and match. Add item: image, name and color required. Range-bound sliders (1–10) and fixed spinners. Save outfit: blank name defaults to "My Outfit". | Edit-mode image requirement is wrong. No maximum length on text fields. Color is free text. |
| Error handling | Partial | 55 | Network failures show a `Toast` everywhere. 401 → clear token → login, in Wardrobe and Outfits only. | No loading or empty states. 401 isn't handled on Generate, Add/Edit, Delete or Save Outfit. Raw JSON error on register. Generic "Server error: <code>" messages. Callbacks that call `getContext()` in `FragGenerate`, `FragOutfits` and `FragWardrobe` delete don't check `isAdded()`, so they can crash if the user navigates away mid-request (*Inferred*). |

---

## Section 4: Screen-by-Screen Analysis

### 4.1 Login (`FragLogin`)
- **Purpose:** authenticate an existing user.
- **Files:** `…/fitch/FragLogin.java`, `res/layout/frag_login.xml`, `UserLogin.java`, `TokenResponse.java`, `AuthManager.java`.
- **UI components:** title, email and password `TextInputLayout`s (password visibility toggle), Login button, "Sign up" link.
- **Interactions:** Login → validate → `POST /auth/login` → save token → Wardrobe. The sign-up link opens Register. The screen auto-skips to Wardrobe when a token exists (`:56-62`).
- **Missing:** loading/disabled state while the request runs; distinguishing 401 from 5xx; keyboard "Done" action.
- **Backend dependency:** `POST /auth/login` (returns `access_token`, expires after 60 min by default per `.env.example:5`).
- **Known or potential problems:** login is left on the back stack (§3 Navigation). An expired token still auto-skips to Wardrobe, which recovers through its 401 handler. Layout is not scrollable (landscape risk).
- **Completion:** 90%.

### 4.2 Register (`FragRegister`)
- **Purpose:** create an account, then log in automatically.
- **Files:** `…/fitch/FragRegister.java`, `res/layout/frag_register.xml`, `UserCreate.java`, `UserPublic.java`.
- **UI components:** display name, email, password and confirm-password fields; Register button; "Login" link.
- **Interactions:** validate → `POST /auth/register` → `POST /auth/login` → Wardrobe. If auto-login fails, it navigates to Login.
- **Missing:** a parsed error message (it currently shows raw JSON); loading state.
- **Backend dependency:** `POST /auth/register` (409 on duplicate email, 422 on invalid input), `POST /auth/login`.
- **Known or potential problems:** raw `errorBody().string()` is displayed (`:157-166`). Registration leaves a Login → Register → Wardrobe stack. Five stacked fields in a non-scrolling `LinearLayout` will very likely clip in landscape (*Inferred*).
- **Completion:** 85%.

### 4.3 Wardrobe (`FragWardrobe` + `AdaptWardrobe`)
- **Purpose:** home screen; browse, search and filter clothing; entry point to add/edit/delete; logout.
- **Files:** `FragWardrobe.java`, `AdaptWardrobe.java`, `frag_wardrobe.xml`, `item_wardrobe_card.xml`.
- **UI components:** header with Logout, `SearchView`, category `ChipGroup` (All/Top/Bottom/Shoes/Outerwear), 2-column `RecyclerView` grid, add FAB; each card has an image, name, category, and Edit/Delete icons.
- **Interactions:** all are functional. Search and filter happen on the client (`filterClothes()`); the FAB opens Add Item; Edit opens Add Item pre-filled; Delete asks for confirmation then deletes; Logout clears the token and opens Login.
- **Missing:** empty state ("Your wardrobe is empty"), loading indicator, pull-to-refresh, item detail view (the issue lists a "clothing item detail screen"; **none exists**, Edit doubles as the detail view).
- **Backend dependency:** `GET /items`, `DELETE /items/{id}`.
- **Known or potential problems:** images always show the placeholder (§5). `BitmapFactory.decodeFile` on full-size JPEGs in `onBindViewHolder` (`AdaptWardrobe.java:40`) will cause jank or out-of-memory errors once images work. Double fetch on first display. `notifyDataSetChanged` (lint).
- **Completion:** 80%.

### 4.4 Add / Edit Item (`FragAddItem`)
- **Purpose:** create a clothing item, or edit an existing one when it receives an `item_id` argument.
- **Files:** `FragAddItem.java`, `frag_add_item.xml`, `ClothingItem.java`, `res/xml/file_paths.xml`, the `FileProvider` entry in `AndroidManifest.xml:42-50`.
- **UI components:** back "<" text button, image preview (tap → Take Photo / Choose from Gallery), name, category spinner (Top/Bottom/Shoes/Outerwear), color text field, pattern spinner (8 values), formality and warmth sliders (1–10), waterproof checkbox, submit button.
- **Interactions:** all are functional. Camera permission is requested at runtime. The submit button reads "Save Changes" in edit mode.
- **Missing:** an edit-mode title; loading/disabled submit; saving state across rotation; durable image storage or upload.
- **Backend dependency:** `POST /items`, `PUT /items/{id}`. The backend stores `image_uri` as a string and has no file-upload endpoint.
- **Known or potential problems:** (1) `imageUri` vs `image_uri`, so the image is dropped. (2) Edit is blocked by the required-image check. (3) If the camera app causes a rotation, the result is lost because `photoUri` resets to `null` (*Inferred*). (4) `MediaStore.Images.Media.getBitmap` is deprecated and decodes the full image on the main thread. (5) Uppercasing the category uses the default locale (`toUpperCase()` `:253`, lint `DefaultLocale`).
- **Completion:** add 75%, edit 50%.

### 4.5 Generate Outfit (`FragGenerate`)
- **Purpose:** choose categories, generate a random outfit, adjust it, save it.
- **Files:** `FragGenerate.java`, `frag_generate.xml` (input view), `frag_generated_outfit.xml` (result view), `item_generated_card.xml`.
- **UI components:** input view with item count, 4 category checkboxes (all checked by default) and a Generate button. Result view with back "<", item cards (tap to select), Regenerate Selected, Regenerate All, and Save Outfit (with a name dialog).
- **Interactions:** all are functional. The result view is added and removed programmatically inside a `FrameLayout` (`:73-78`, `:197-214`).
- **Missing:** use of the backend scoring endpoint; CLEAN/DIRTY filtering; a friendlier rule when a category is empty (skip it instead of aborting); loading state; system Back handling for the result view.
- **Backend dependency:** `GET /items`, `POST /outfits`. Unused: `GET /items/outfits`.
- **Known or potential problems:** the default all-categories selection fails for any user without outerwear. The result layout isn't scrollable (`containerOutfitItems` uses `layout_weight=1`), so 4 cards likely clip in landscape. Callbacks call `Toast.makeText(getContext(), …)` without `isAdded()` checks. The "Regenerate Selected" and "Regenerate All" margins are swapped (`frag_generated_outfit.xml:74,86`), a cosmetic issue.
- **Completion:** 75%.

### 4.6 Saved Outfits (`FragOutfits` + `AdaptOutfits`)
- **Purpose:** list and delete saved outfits.
- **Files:** `FragOutfits.java`, `AdaptOutfits.java`, `frag_outfits.xml`, `item_outfit_card.xml`.
- **UI components:** title and a vertical `RecyclerView`; each card shows the name, formatted date, a text list of items, and a delete icon.
- **Interactions:** delete with confirmation works. Cards are not clickable.
- **Missing:** empty state, loading state, outfit detail (`GET /outfits/{id}` exists on the backend), item images, rename.
- **Backend dependency:** `GET /items`, `GET /outfits`, `DELETE /outfits/{id}`.
- **Known or potential problems:** if `GET /items` fails, outfits still load but show "Item #id" (acceptable fallback).
- **Completion:** 70%.

### 4.7 Host (`MainActivity`)
- Sets up edge-to-edge, the `NavHostFragment` and the bottom nav, and hides the bottom nav on auth screens. 100% for its scope. Navigation issues are covered in §3.

---

## Section 5: Backend Integration Matrix

All calls go through `ApiClient` (Retrofit) to the real FastAPI backend. **No mock or hardcoded data exists in the app.** "Auth" means the request carries a Bearer token. The interceptor adds it to every request when a token is stored, and every backend route except register and login requires it.

| UI screen / workflow | Method & endpoint | Frontend status | Auth | Real / Mock | Missing integration work |
| --- | --- | --- | --- | --- | --- |
| Register | `POST /auth/register` | Implemented | No | Real | Parse `detail` from 409/422 error bodies |
| Login / auto-login after register | `POST /auth/login` | Implemented | No | Real | Tell 401 apart from 5xx |
| (none) | `GET /auth/me` | Declared, **unused** | Yes | n/a | Optional: validate the token at startup or show the user's name |
| (none) | `PATCH /auth/password` | **Not implemented** | Yes | n/a | Optional (P2) |
| Wardrobe list, Generate, Outfits (name lookup) | `GET /items?status=` | Implemented (`status` always `null`) | Yes | Real | Handle 401 consistently |
| Add item | `POST /items` | Implemented, **image field broken** | Yes | Real | Send `image_uri` (e.g. `@SerializedName("image_uri")`); store the image durably |
| Edit item | `PUT /items/{id}` | Implemented, **blocked by validation** | Yes | Real | Pass the existing `image_uri`; don't require a new photo |
| Delete item | `DELETE /items/{id}` | Implemented | Yes | Real | Backend: cascade or block deletes of items used in outfits |
| (none) | `POST /items/{id}/clean`, `/dirty`, `POST /items/laundry/reset` | **Not implemented** | Yes | n/a | Optional laundry feature (P2) |
| Generate (scored) | `GET /items/outfits` | **Not used**; generation is random on the client | Yes | n/a | Optional: call the scoring engine (returns top 10 TOP+BOTTOM+SHOES combos of CLEAN items) |
| Save outfit | `POST /outfits` | Implemented | Yes | Real | Handle 401 |
| Saved outfits list | `GET /outfits` | Implemented | Yes | Real | Empty state |
| (none) | `GET /outfits/{id}` | **Not implemented** | Yes | n/a | Outfit detail screen (P2) |
| (none) | `PATCH /outfits/{id}` | **Not implemented** | Yes | n/a | Rename outfit (P2) |
| Delete outfit | `DELETE /outfits/{id}` | Implemented | Yes | Real | (none) |

**Cross-cutting integration issues**
- **Base URL** `http://127.0.0.1:8000/` is hardcoded (`ApiClient.java:13`). On an emulator this needs `adb reverse tcp:8000 tcp:8000`; the alternative is `10.0.2.2`, and a physical device needs the host's LAN IP. It isn't configurable through `BuildConfig` or documented in the README.
- **Field mismatch:** `ClothingItem.imageUri` vs backend `image_uri` (`backend/schemas.py:15,33`). Pydantic silently ignores the unknown key.
- **Image storage:** the backend has no upload endpoint and only stores a string, so images can only be device-local. Acceptable for the MVP if stored in `filesDir`, not `cacheDir`.
- **Logging:** `HttpLoggingInterceptor.Level.BODY` for all build types prints login passwords and JWTs to logcat.
- **Token expiry:** 60 min by default. Only Wardrobe and Outfits react to 401.

---

## Section 6: Course Requirements Compliance

| Requirement | Status | Evidence | Work Remaining |
| --- | --- | --- | --- |
| Portrait and landscape support | **Partial** (portrait OK, landscape Unverified/at risk) | No `res/layout-land/`. Only `FragGenerate` saves instance state (`FragGenerate.java:47-68`). Non-scrolling `frag_login.xml`, `frag_register.xml`, `frag_generated_outfit.xml`. `FragAddItem` loses its photo on rotation. | Make the three layouts scrollable (or add `layout-land` variants). Save `photoUri`/image path in `FragAddItem`. Test every screen in both orientations on a device. |
| Multiple application screens | **Complete** | 6 navigation destinations (`nav_graph.xml`) plus an in-fragment result screen: Login, Register, Wardrobe, Add/Edit Item, Generate (+ Generated Outfit), Saved Outfits. | Fix back-stack behavior so the screens connect correctly. |
| Input validation | **Partial** | Login/Register (`FragLogin.java:65-87`, `FragRegister.java:57-122`). Add Item (`FragAddItem.java:260-280`). Generate requires ≥ 1 category (`FragGenerate.java:100-103`). | Fix the edit-mode image rule; optional max lengths. |
| Error handling | **Partial** | `onFailure` Toasts on all calls; 401 handling in `FragWardrobe.java:155-159` and `FragOutfits.java:102-106`. | Loading and empty states; consistent 401 handling; readable server error messages; `isAdded()` guards. |
| User data collection | **Complete** | Registration (name, email, password) and clothing attributes (name, category, color, pattern, formality, warmth, waterproof, photo). | Make sure the photo is actually saved (see next row). |
| Persistent user data storage | **Partial** | Users, items and outfits are stored in PostgreSQL through FastAPI. The JWT is saved in SharedPreferences, so the session survives restarts. **Images are not persisted** (field mismatch plus `cacheDir`). | Fix `image_uri` mapping and move images to `filesDir`. |

---

## Section 7: Remaining Frontend Work

Effort is in developer-hours for one developer. **[Fix]** = existing code needs completion or debugging. **[New]** = functionality that is entirely missing.

### P0: Required for a functional MVP or course requirement

| # | Task | Type | Est. | Dependencies | Files |
| --- | --- | --- | --- | --- | --- |
| P0-1 | Persist clothing images | Fix | 1.5 h | None | `ClothingItem.java`, `FragAddItem.java:283-296` |
| P0-2 | Unblock edit item flow | Fix | 1.0 h | P0-1 | `FragWardrobe.java:51-65`, `FragAddItem.java:131-179, 260-280`, `frag_add_item.xml:31` |
| P0-3 | Make backend URL work on emulator/device | Fix | 1.0 h | Backend running | `ApiClient.java:13`, `app/build.gradle.kts`, `README.md` |
| P0-4 | Fix authentication back stack | Fix | 1.0 h | None | `FragLogin.java:58,100`, `FragRegister.java:140,144,152`, `FragWardrobe.java:88-91`, `nav_graph.xml` |
| P0-5 | Landscape layout and rotation state | Fix | 2.5 h | None | `frag_login.xml`, `frag_register.xml`, `frag_generated_outfit.xml`, `FragAddItem.java` |
| P0-6 | Empty and loading states for core screens | New | 1.5 h | None | `frag_wardrobe.xml`, `frag_outfits.xml`, `FragWardrobe.java`, `FragOutfits.java`, `FragGenerate.java` |
| P0-7 | End-to-end manual test pass + bug buffer | Fix | 1.5 h | P0-1…P0-6, backend | All |
| | **P0 total** | | **10.0 h** | | |

**P0-1 Persist clothing images.** Add `@SerializedName("image_uri")` to `ClothingItem.imageUri` (Gson is already a dependency). Write captured images to `context.getFilesDir()` instead of `getCacheDir()` so the OS can't clear them.
*Acceptance:* after adding an item with a photo, killing the app and reopening it, the wardrobe card shows the photo. `GET /items` returns a non-null `image_uri`.

**P0-2 Unblock edit item flow.** Pass `item_image_uri` in the edit bundle. In edit mode, don't require a new photo when one exists; keep the existing `image_uri` if the user doesn't pick one. Change the header to "Edit Item" in edit mode.
*Acceptance:* editing only the name of an existing item saves successfully and the change appears in the wardrobe.

**P0-3 Make backend URL work on emulator/device.** Move `BASE_URL` to a `buildConfigField` (or a string resource) defaulting to `http://10.0.2.2:8000/` for the emulator. Document the `adb reverse` and LAN-IP options in the README. Run the backend with `--host 0.0.0.0` for physical devices.
*Acceptance:* a fresh clone plus the README steps lets a teammate log in from the emulator.

**P0-4 Fix authentication back stack.** On successful login/register and on the auto-skip, navigate with `NavOptions.setPopUpTo(R.id.navigation_login, true)`, or change the start destination to Wardrobe with an auth redirect. On logout, pop the whole graph.
*Acceptance:* Back from Wardrobe after login exits the app. Back from Login after logout does not show wardrobe data. Switching tabs never shows Login.

**P0-5 Landscape layout and rotation state.** Wrap the login, register and generated-outfit layouts in a `ScrollView`/`NestedScrollView`. Save `photoUri` and the temporary image path in `FragAddItem.onSaveInstanceState`.
*Acceptance:* every screen is fully usable in both orientations on a phone emulator. Rotating mid-form keeps all entered data and the photo. A photo taken while rotated is kept.

**P0-6 Empty and loading states for core screens.** Add a `ProgressBar` (indeterminate) and a "no items / no outfits yet" `TextView` to Wardrobe and Outfits. Disable the Generate/Save buttons while requests run.
*Acceptance:* a new user sees helpful empty messages; a slow network shows a spinner; a double tap doesn't submit twice.

**P0-7 End-to-end manual test pass + bug buffer.** Walk through register → add 4 items → edit → delete → generate → save → view → delete outfit → logout, in portrait and landscape, and fix what breaks.
*Acceptance:* the whole walkthrough completes with no crash or dead end; results are recorded in the PR/issue.

### P1: Quality, integration and reliability

| # | Task | Type | Est. | Dependencies | Files |
| --- | --- | --- | --- | --- | --- |
| P1-1 | Readable server error messages | Fix | 0.5 h | None | `FragRegister.java:156-167`, `FragLogin.java:102-105` |
| P1-2 | Consistent 401 / `isAdded()` handling | Fix | 1.0 h | None | `FragGenerate.java`, `FragAddItem.java`, `FragOutfits.java:126-144`, `FragWardrobe.java:180-198` |
| P1-3 | Generate: skip empty categories instead of aborting | Fix | 0.5 h | None | `FragGenerate.java:144-157` |
| P1-4 | Generate: system Back returns to input view | Fix | 0.5 h | None | `FragGenerate.java:197-214` |
| P1-5 | Restrict HTTP body logging to debug builds | Fix | 0.25 h | None | `ApiClient.java:23-24`, `app/build.gradle.kts` |
| P1-6 | Lower `minSdk` so the app runs on common devices | Fix | 0.5 h | None | `app/build.gradle.kts:13` |
| P1-7 | Down-sample images off the UI thread | Fix | 1.0 h | P0-1 | `AdaptWardrobe.java:39-44`, `FragGenerate.java:372-381`, `FragAddItem.java:188,207` |
| P1-8 | Warn before deleting an item used in saved outfits | Fix | 0.5 h FE (+ backend decision) | **Backend:** decide whether to block the delete, delete empty outfits, or keep them (`docs/backend-status.md` D1) | `FragWardrobe.java:67-78`, `FragOutfits.java` |
| P1-9 | Instrumented smoke tests for critical flows | New | 2.5 h | P0-3, P0-4 | `app/src/androidTest/` |
| | **P1 total** | | **≈7.25 h** | | |

**P1-1 Readable server error messages.** Parse `{"detail": …}` and show "Email already registered" instead of raw JSON. Show "Server error, try again" for 5xx on login.
*Acceptance:* a duplicate email shows a one-line readable error.

**P1-2 Consistent 401 / `isAdded()` handling.** Add a shared helper so every callback checks `isAdded()` and that any 401 clears the token and opens Login.
*Acceptance:* with an expired token, any screen returns to Login without crashing.

**P1-3 Generate: skip empty categories instead of aborting.** With all 4 categories checked by default, a user with no outerwear currently gets an error. Generate from the non-empty categories and warn only if *all* are empty.
*Acceptance:* a wardrobe with only top, bottom and shoes generates with the default checkboxes.

**P1-4 Generate: system Back returns to input view.** Register an `OnBackPressedCallback` while the result view is shown.
*Acceptance:* system Back on the result returns to category selection.

**P1-5 Restrict HTTP body logging to debug builds.** Use `Level.BODY` only when `BuildConfig.DEBUG`, otherwise `NONE`.
*Acceptance:* a release build shows no request bodies in logcat.

**P1-6 Lower `minSdk` so the app runs on common devices.** `minSdk = 36` excludes most real devices and older emulator images. Lower it to about 26–29 and check lint for new API-level errors.
*Acceptance:* the app installs on an API 30 emulator.

**P1-7 Down-sample images off the UI thread.** Decode images with `inSampleSize` (or similar, without adding dependencies).
*Acceptance:* scrolling a 20-item wardrobe with photos is smooth with no out-of-memory errors.

**P1-8 Warn before deleting an item used in saved outfits.** The delete already succeeds on the backend, but it silently removes the item from saved outfits and can leave empty ones. Once the backend owner decides the behavior, mention affected outfits in the delete confirmation and handle empty outfits in the Outfits list.
*Acceptance:* the user is told before deleting an item that's in saved outfits, and no empty outfit appears in the Outfits list without explanation.

**P1-9 Instrumented smoke tests for critical flows.** Espresso tests for login validation and the add-item form validation. Optionally, a mocked-server test for the wardrobe list.
*Acceptance:* `connectedDebugAndroidTest` passes with at least 3 meaningful tests.

### P2: Optional / deferrable

| # | Task | Type | Est. | Files / notes |
| --- | --- | --- | --- | --- |
| P2-1 | Use backend scoring engine `GET /items/outfits` for generation | New | 2.0 h | `ApiService.java`, `FragGenerate.java`; the backend only scores TOP+BOTTOM+SHOES |
| P2-2 | Outfit detail screen with item images (`GET /outfits/{id}`) | New | 2.0 h | New fragment + nav destination |
| P2-3 | Rename outfit (`PATCH /outfits/{id}`) | New | 1.0 h | `FragOutfits.java`, `AdaptOutfits.java` |
| P2-4 | Item detail (read-only) screen | New | 1.5 h | New fragment |
| P2-5 | Laundry status (clean/dirty) UI | New | 2.0 h | Wardrobe card + endpoints |
| P2-6 | Move hardcoded strings/colors to resources; dark-mode-safe colors; content descriptions | Fix | 2.0 h | All layouts (lint: 61 HardcodedText, 6 ContentDescription) |
| P2-7 | Introduce ViewModels for state across rotation | Fix | 3.0 h | Would add `lifecycle-viewmodel` (a new dependency; the issue asks not to add dependencies during the audit, so defer) |
| P2-8 | Repo hygiene: untrack `local.properties`, `build/`, `.gradle/`, `.idea/` caches | Fix | 0.25 h | `.gitignore` |
| P2-9 | Change password screen (`PATCH /auth/password`) | New | 1.0 h | New fragment |

---

## Section 8: Recommended Development Schedule (Nov 16–30, 2026)

**Capacity:** about 6–7 h/week × 2 weeks ≈ **13–14 h**. Thanksgiving (Thu Nov 26) may reduce week-2 availability.
**Demand:** P0 = 10 h; P0 + P1 ≈ 17.25 h; everything ≈ 32 h.
**Conclusion: the remaining P0 + P1 effort exceeds available time.** Reduced, achievable scope: **all P0 (10 h) plus the cheap P1 items P1-1, P1-3, P1-5 and P1-6 (≈ 1.75 h)**, for about 11.75 h, leaving about 1.5–2 h of buffer. Defer P1-2, P1-4, P1-7, P1-8 and P1-9 unless time frees up, and all P2 items.

| Dates | Hours | Work | Exit criteria |
| --- | --- | --- | --- |
| Sun Nov 16 – Tue Nov 18 | 3.25 | P0-3 (base URL + README), P0-1 (image persistence), P1-5 (logging), P1-6 (minSdk) | App connects from an emulator; photos survive restart |
| Wed Nov 19 – Sat Nov 22 | 3.0 | P0-2 (edit flow), P0-4 (back stack), P1-1 (error messages), P1-3 (generate empty category) | Full CRUD works; navigation has no loops |
| Sun Nov 23 – Tue Nov 25 | 2.5 | P0-5 (landscape + rotation state) | Every screen usable in landscape; rotation keeps data |
| Wed Nov 26 – Fri Nov 28 | 1.5 | P0-6 (empty/loading states) | Empty and slow-network states look intentional |
| Sat Nov 29 – Sun Nov 30 | 1.5 (+ buffer) | P0-7 end-to-end test pass in both orientations against the live backend; bug fixes; freeze | Demo script passes; final build tagged |
| Mon Dec 1 | (none) | **Submission** | (none) |

**Backend dependencies to request now (by Nov 19):** confirm the backend can be run with `--host 0.0.0.0` for device testing; decide what should happen to saved outfits when one of their items is deleted (P1-8; the delete itself works); confirm `image_uri` is the intended field for images.

**Minimum functionality that must work by Dec 1:** register/login/logout; add, list, edit and delete items with photos that persist; generate and save an outfit; view and delete saved outfits; every screen usable in portrait and landscape; visible validation and error messages.

---

## Section 9: Risks and Blockers

### Build and test status (actual results)

| Check | Result | Notes |
| --- | --- | --- |
| `./gradlew assembleDebug` | **PASS** (*Verified*) | Built in WSL/Linux with JDK 17. Produced `app-debug.apk` (about 17 MB). Gradle auto-installed SDK Platform 37 and Build-Tools 36. The committed `local.properties` (Windows path) had to be overridden locally to build; the override was **not** committed. |
| `./gradlew testDebugUnitTest` | **PASS: 1 test, 0 failures** (*Verified*) | The only test is the template `ExampleUnitTest.addition_isCorrect` (`2 + 2 == 4`), so there is **no real coverage**. |
| `./gradlew lintDebug` | **0 errors, 114 warnings** (*Verified*) | HardcodedText 61, SetTextI18n 15, ContentDescription 6, DefaultLocale 5, Overdraw 4, NewerVersionAvailable 3, UnusedResources 3, NotifyDataSetChanged 2, ScopedStorage 1, others. |
| Instrumented tests | **Not run** | No emulator/device was available to the audit. The only test is the template `ExampleInstrumentedTest.useAppContext`. |
| Manual UI walkthrough | **Not performed** | Every runtime claim in this report is static or inferred. |
| Compiler notes | Deprecated API (`MediaStore.Images.Media.getBitmap`) and an unchecked cast in `FragGenerate.java:51,55` | Warnings only. |

**Test coverage gaps:** none of the critical workflows (auth, item CRUD, generation, save outfit) has an automated frontend test. The backend has 12 API tests in `tests/test_api.py`, which were out of scope and not run.

### Ranked risks

| # | Severity | Risk | Mitigation |
| --- | --- | --- | --- |
| 1 | **Critical** | Images never persist (field mismatch + `cacheDir`); a wardrobe with only placeholder icons undermines the demo | P0-1 (1.5 h); do it first |
| 2 | **Critical** | Edit item can't be saved without picking a new photo | P0-2 |
| 3 | **High** | Emulator/device can't reach the backend at `127.0.0.1` without undocumented `adb reverse`; demo-day connectivity failure | P0-3; rehearse the setup on the presentation machine |
| 4 | **High** | Landscape is a course requirement but untested; non-scrolling layouts and lost Add Item state | P0-5 and a device test in both orientations |
| 5 | **High** | No automated tests and no runtime verification so far; unknown crash paths (e.g. `getContext()` null after leaving a screen) | P0-7 manual pass; P1-2 if time allows |
| 6 | **Medium** | `minSdk 36` limits test and demo devices to Android 16+ | P1-6 |
| 7 | **Medium** | Back-stack loop and logout leaving authenticated screens reachable | P0-4 |
| 8 | **Low** | Deleting an item in a saved outfit silently removes it from that outfit and can leave empty outfits *(corrected: the delete succeeds; it does not fail on a foreign key)* | P1-8; coordinate with backend |
| 9 | **Medium** | The schedule has almost no slack (≈ 12 h of work in 13–14 h); Thanksgiving week | Strict P0-first ordering; freeze on Nov 30 |
| 10 | **Low** | Committed `local.properties` and build/IDE artifacts cause merge noise and break builds on other machines | P2-8 |
| 11 | **Low** | Passwords/JWT in logcat from BODY logging | P1-5 |
| 12 | **Low** | Hardcoded light colors with a `DayNight` theme may give poor contrast in dark mode (*Unverified*) | P2-6 or force a light theme |
| 13 | **Low** | Missing assets: only system drawables (`@android:drawable/…`) for icons; no custom category icons | Acceptable for MVP |

---

## Section 10: Final Recommendations

**Ready:**
- Login, registration and logout with validation and JWT session persistence
- Wardrobe list with search and category filter
- Add item with camera or gallery and full attribute inputs
- Delete item and delete outfit with confirmation
- Outfit generation with regenerate options; saving outfits; listing saved outfits
- A building APK and a real backend integration with no mocks

**Partially implemented:**
- Image handling (captured but not persisted)
- Edit item (blocked)
- Navigation (back-stack bugs)
- Landscape support (no scroll or rotation state)
- Error handling (no loading or empty states; inconsistent 401 handling)
- Outfit generation (random rather than the backend scoring engine)

**Entirely missing:**
- Loading and empty states
- Item detail and outfit detail screens
- Outfit rename
- Laundry status UI
- Change password
- Any meaningful automated frontend tests

**Top five priorities:**
1. P0-1: persist images (`image_uri` mapping and `filesDir`)
2. P0-2: unblock edit item
3. P0-3: configurable base URL plus README run steps for emulator and device
4. P0-5: landscape usability and rotation state
5. P0-4 + P0-6: fix the auth back stack and add loading/empty states, then run the P0-7 end-to-end test

**On track for December 1?** **Conditionally yes.** The app is about 70% complete and structurally sound, and every remaining P0 item is a focused fix, not a rewrite. Finishing on time requires keeping to the reduced scope in §8 (P0 plus 4 small P1 items, about 12 h) and starting the image and connectivity fixes immediately. Adding P2 features (the scoring engine, detail screens) before P0 is finished would put the deadline at risk.
