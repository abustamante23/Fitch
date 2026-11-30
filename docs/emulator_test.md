Run this 10-minute end-to-end walkthrough on your Android emulator (pointed at your DigitalOcean backend or local backend) while keeping Logcat open to catch any hidden exceptions or leaked tokens.

1. Pre-Flight & Security Check (1 Min)
Verify Build Variant & Logs: Confirm you are running the target build (test both debug and a release build if possible).

Logcat Check (FE-01, FE-07): Filter Logcat by OkHttp or Fitch. Verify requests hit your configured DigitalOcean URL (or 10.0.2.2:8000) and that in a release build, Authorization: Bearer ... headers and plain-text passwords are never printed.

2. Authentication & Back Stack (FE-05, FE-07) (2 Mins)
Duplicate Email Error: On Register, enter an email that already exists in your database.

Pass: Displays a clean, human-readable message (no raw {"detail": ...} JSON), and the submit button re-enables.

New Registration & Auto-Login: Register a brand-new user account.

Pass: Navigates directly to Wardrobe.

Back Button Trap Check: From Wardrobe, press the Android system Back button.

Pass: Exits/minimizes the app—does not return to Register or Login.

Empty State (FE-08): On the fresh account's Wardrobe and Saved Outfits tabs, verify loading spinners disappear and clear empty-state messages appear (distinct from network error messages).

Logout & Re-Login: Log out, then press the system Back button.

Pass: Cannot navigate back into Wardrobe. Log back in with your new credentials and confirm you land on Wardrobe.

3. Wardrobe CRUD, Image Upload & Rotation (FE-02, FE-03, FE-06, FE-08) (3 Mins)
Add Item + Gallery Upload: Tap Add Item, fill out name/category (TOP)/color/pattern, and pick an image from the gallery.

Pass: Loading feedback shows during upload, double-tapping submit is blocked while in flight, and the item + remote image appear in Wardrobe.

Rotation & State Preservation (FE-06): Tap Add Item again, type a name ("Black Jeans"), select category (BOTTOM), and attach a photo (test both gallery and camera capture). Rotate the emulator to Landscape before saving.

Pass: Form fields, category, and attached photo preview remain intact; layout scrolls cleanly without clipping the Save button; Save succeeds.

Add Shoes: Add at least one SHOES item (with or without an image; if without, verify the placeholder image displays cleanly in Wardrobe).

Edit Without Replacing Image (FE-03): Open an existing item with an image to edit it.

Pass: Screen title reads "Edit Item", existing remote photo is displayed, and saving a name/color change without selecting a new photo succeeds and preserves the original image.

Replace Image & App Persistence (FE-02): Edit an item and select a new image, then save. Force-close/restart the app.

Pass: Updated image loads from DigitalOcean after restart.

4. Backend Outfit Scoring & Edge Cases (FE-04, FE-06, FE-08, FE-09) (3 Mins)
Category Explanation (FE-04): Open Generate.

Pass: Incompatible checkboxes (like OUTERWEAR) are removed or disabled with a clear note that outfits use one clean TOP, BOTTOM, and SHOES.

Generate & Landscape Check: Tap Generate (confirm button disables while loading). Once results appear, rotate to Landscape.

Pass: Shows outfits[0] (TOP, BOTTOM, SHOES in order), renders color swatches (color_hex or primary_color text fallback), does not display raw scores as X/10 or %, and scrolls cleanly in landscape without re-fetching on rotation.

Regenerate All & Selected: Tap Regenerate All multiple times.

Pass: Steps through returned recommendations locally (and handles the size == 1 or end-of-list case cleanly). Confirm Regenerate Selected is either disabled with an explanation or only steps to matching combinations.

System Back from Results (FE-09): Press the Android system Back button on the generated outfit view.

Pass: Returns cleanly to the outfit-selection view (preserving state) without breaking bottom navigation.

Save, View & Delete Outfit + Item Deletion Integrity: Save the generated outfit, open Saved Outfits, and verify it renders. Then delete one of the wardrobe items used in that saved outfit and re-check Saved Outfits to ensure no crash occurs.

Empty Recommendation Handling (FE-04): Using an account with zero items (or missing SHOES), tap Generate.

Pass: Does not crash; clearly explains which clean category (TOP, BOTTOM, or SHOES) is missing.

5. Offline / 401 Resilience Check (FE-07) (1 Min)
Toggle Airplane Mode on the emulator and refresh Wardrobe.

Pass: Spinner stops, human-readable network error displays (distinct from "empty wardrobe"), and navigating away mid-request causes zero crashes.