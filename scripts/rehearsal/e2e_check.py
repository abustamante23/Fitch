#!/usr/bin/env python3
"""End-to-end API validation for the release rehearsal (standard library only).

Registers two throwaway accounts and exercises every endpoint in docs/api.md, including the
documented error responses (400, 401, 404, 409, 413, 415, 422) and ownership isolation. Every
check compares the exact HTTP status and, where documented, the exact ``detail``. The accounts
have no delete endpoint, so they stay in the database, but every item and outfit the check
creates is deleted at the end (also after a failure).

    python3 scripts/rehearsal/e2e_check.py --base-url http://127.0.0.1:8000

Exit codes: 0 every check passed, 1 a check failed.
"""

import argparse
import hashlib
import secrets
import sys
import urllib.error
import urllib.request
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # scripts/ (smoke_test)
from smoke_test import Api, SmokeFailure, expect_equal, expect_status, expect_true  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from seed_fixtures import png  # noqa: E402

MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # the default MAX_IMAGE_UPLOAD_BYTES; the rehearsal doesn't change it


def detail(response):
    return response.json().get("detail")


def raw_get(base_url, path, headers):
    """GET with arbitrary headers (If-None-Match), returning (status, headers, body)."""
    req = urllib.request.Request(base_url.rstrip("/") + path, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, resp.headers, resp.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers, exc.read()


class EndToEnd:
    def __init__(self, api, out=print):
        self.api, self.out = api, out
        self.checks = 0
        self.created = []  # (token, kind, id) for cleanup

    def ok(self, what):
        self.checks += 1
        self.out(f"ok    {what}")

    def status(self, response, expected, what, expected_detail=None):
        expect_status(response, expected, what)
        if expected_detail is not None:
            expect_equal(detail(response), expected_detail, f"{what}: detail")
        self.ok(f"{what} -> {expected}")
        return response

    def account(self, label):
        email = f"e2e-{label}-{uuid.uuid4().hex[:8]}@example.com"
        password = "E2e-" + secrets.token_urlsafe(18)
        body = self.status(self.api.request("POST", "/auth/register", json_body={
            "email": f"  {email.upper()} ", "display_name": f"  E2E {label} ", "password": password}),
            201, f"register {label}").json()
        expect_equal((body["email"], body["display_name"]), (email, f"E2E {label}"), "register normalizes email and name")
        expect_equal(sorted(body), ["created_at", "display_name", "email", "id", "updated_at"], "register response fields")
        token = self.status(self.api.request("POST", "/auth/login", json_body={"email": email, "password": password}),
                            200, f"login {label}").json()["access_token"]
        return {"email": email, "password": password, "token": token, "id": body["id"]}

    def item(self, token, **fields):
        body = {"name": "E2E item", "category": "TOP", "primary_color": "white", **fields}
        item = expect_status(self.api.request("POST", "/items", token=token, json_body=body), 201, "create item").json()
        self.created.append((token, "items", item["id"]))
        return item

    def run(self):
        api = self.api
        self.status(api.request("GET", "/health"), 200, "GET /health")
        expect_equal(api.request("GET", "/health").json(), {"status": "ok"}, "health body")

        # --- Authentication -------------------------------------------------------------------
        a, b = self.account("a"), self.account("b")
        ta, tb = a["token"], b["token"]
        self.status(api.request("POST", "/auth/register", json_body={
            "email": a["email"].upper(), "display_name": "Dup", "password": "Whatever-123"}),
            409, "register duplicate email (other case)", "Email already registered")
        self.status(api.request("POST", "/auth/register", json_body={
            "email": "not-an-email", "display_name": "", "password": "short"}), 422, "register invalid fields")
        self.status(api.request("POST", "/auth/login", json_body={"email": a["email"], "password": "Wrong-password-1"}),
                    401, "login wrong password", "Invalid credentials")
        self.status(api.request("POST", "/auth/login", json_body={"email": "nobody-" + a["email"], "password": "x" * 9}),
                    401, "login unknown email", "Invalid credentials")
        me = self.status(api.request("GET", "/auth/me", token=ta), 200, "GET /auth/me").json()
        expect_equal((me["id"], me["email"]), (a["id"], a["email"]), "/auth/me identity")
        self.status(api.request("GET", "/auth/me"), 401, "GET /auth/me without token", "Not authenticated")
        self.status(api.request("GET", "/auth/me", token="not.a.jwt"), 401, "GET /auth/me malformed token",
                    "Invalid authentication credentials")
        forged = ta[: ta.rindex(".") + 1] + ("A" if ta[-1] != "A" else "B") * 8
        self.status(api.request("GET", "/items", token=forged), 401, "GET /items wrongly signed token",
                    "Invalid authentication credentials")

        # --- Items ----------------------------------------------------------------------------
        top = self.status(api.request("POST", "/items", token=ta, json_body={
            "name": "  White Tee ", "category": "top", "primary_color": "White", "pattern": "solid",
            "formality": 3, "warmth": 4, "notes": "favorite"}), 201, "POST /items").json()
        self.created.append((ta, "items", top["id"]))
        expect_equal({k: top[k] for k in ("name", "category", "pattern", "formality", "warmth", "waterproof", "status",
                                         "image_uri", "notes", "user_id")},
                     {"name": "White Tee", "category": "TOP", "pattern": "SOLID", "formality": 3, "warmth": 4,
                      "waterproof": False, "status": "CLEAN", "image_uri": None, "notes": "favorite", "user_id": a["id"]},
                     "item create normalization")
        invalid = self.status(api.request("POST", "/items", token=ta, json_body={
            "name": " ", "category": "HAT", "primary_color": "x", "formality": 11, "waterproof": "yes"}),
            422, "POST /items invalid fields")
        expect_equal(sorted(e["loc"][-1] for e in detail(invalid)), ["category", "formality", "name", "waterproof"],
                     "422 lists every invalid field")
        for field, value in (("formality", 5.0), ("formality", "5"), ("warmth", True), ("waterproof", 1)):
            self.status(api.request("POST", "/items", token=ta, json_body={
                "name": "x", "category": "TOP", "primary_color": "b", field: value}), 422, f"strict {field}={value!r}")
        self.status(api.request("POST", "/items", json_body={"name": "x", "category": "TOP", "primary_color": "b"}),
                    401, "POST /items without token", "Not authenticated")

        listed = self.status(api.request("GET", "/items", token=ta), 200, "GET /items").json()
        expect_equal([i["id"] for i in listed], [top["id"]], "GET /items lists own items")
        self.status(api.request("GET", f"/items/{top['id']}", token=ta), 200, "GET /items/{id}")
        self.status(api.request("GET", f"/items/{top['id']}", token=tb), 404, "GET another user's item", "Item not found")
        self.status(api.request("GET", "/items/999999999", token=ta), 404, "GET unknown item", "Item not found")
        expect_equal(api.request("GET", "/items", token=tb).json(), [], "other user sees no items")
        updated = self.status(api.request("PUT", f"/items/{top['id']}", token=ta, json_body={
            "name": "White Oxford", "category": "TOP", "primary_color": "white", "formality": 6, "warmth": 4,
            "status": "DIRTY", "user_id": b["id"]}), 200, "PUT /items/{id}").json()
        expect_equal((updated["name"], updated["formality"], updated["status"], updated["user_id"], updated["notes"]),
                     ("White Oxford", 6, "CLEAN", a["id"], "favorite"), "PUT ignores status/user_id, keeps notes")
        self.status(api.request("PUT", f"/items/{top['id']}", token=tb, json_body={
            "name": "x", "category": "TOP", "primary_color": "b"}), 404, "PUT another user's item", "Item not found")
        self.status(api.request("PUT", f"/items/{top['id']}", token=ta, json_body={
            "name": "x", "category": "TOP", "primary_color": "b", "warmth": 0}), 422, "PUT invalid body")
        expect_equal(api.request("GET", f"/items/{top['id']}", token=ta).json()["name"], "White Oxford",
                     "failed PUT changed nothing")

        # --- Laundry --------------------------------------------------------------------------
        dirty = self.status(api.request("POST", f"/items/{top['id']}/dirty", token=ta), 200, "POST dirty").json()
        expect_equal(dirty["status"], "DIRTY", "dirty status")
        expect_equal([i["id"] for i in api.request("GET", "/items?status=DIRTY", token=ta).json()], [top["id"]], "?status=DIRTY")
        expect_equal(api.request("GET", "/items?status=CLEAN", token=ta).json(), [], "?status=CLEAN")
        self.status(api.request("GET", "/items?status=clean", token=ta), 422, "?status=clean (lower case)")
        self.status(api.request("POST", f"/items/{top['id']}/clean", token=tb), 404, "clean another user's item")
        clean = self.status(api.request("POST", f"/items/{top['id']}/clean", token=ta), 200, "POST clean").json()
        expect_equal(clean["status"], "CLEAN", "clean status")
        api.request("POST", f"/items/{top['id']}/dirty", token=ta)
        reset = self.status(api.request("POST", "/items/laundry/reset", token=ta), 200, "POST /items/laundry/reset")
        expect_equal(reset.json(), {"message": "All items set to CLEAN"}, "laundry reset body")
        expect_equal(api.request("GET", f"/items/{top['id']}", token=ta).json()["status"], "CLEAN", "reset cleaned item")

        # --- Images ---------------------------------------------------------------------------
        image = png((200, 30, 30))
        uploaded = self.status(api.request("POST", f"/items/{top['id']}/image", token=ta,
                                           files={"file": ("tee.png", image, "image/png")}), 200, "POST image").json()
        expect_equal(uploaded["item_id"], top["id"], "upload item_id")
        uri = uploaded["image_uri"]
        expect_true(uri.startswith(f"/items/{top['id']}/image?v="), f"relative image_uri: {uri}")
        download = self.status(api.request("GET", uri, token=ta), 200, "GET image")
        expect_equal(download.headers.get("Content-Type"), "image/png", "image content type")
        expect_equal(download.headers.get("Cache-Control"), "private, max-age=86400", "image cache control")
        expect_true(download.body.startswith(b"\x89PNG"), "downloaded bytes are a PNG")
        etag = download.headers.get("ETag")
        expect_true(bool(etag), "image ETag")
        status, _, body = raw_get(api.base_url, uri, {"Authorization": f"Bearer {ta}", "If-None-Match": etag})
        expect_equal((status, body), (304, b""), "If-None-Match revalidation")
        self.ok("GET image with matching ETag -> 304")
        self.status(api.request("GET", uri), 401, "GET image without token")
        self.status(api.request("GET", uri, token=tb), 404, "GET another user's image", "Item not found")
        self.status(api.request("POST", f"/items/{top['id']}/image", token=tb,
                                files={"file": ("x.png", image, "image/png")}), 404, "upload to another user's item")
        self.status(api.request("POST", f"/items/{top['id']}/image", token=ta,
                                files={"file": ("fake.png", b"not an image at all", "image/png")}),
                    415, "upload non-image", "The file is not a valid JPEG, PNG or WebP image.")
        self.status(api.request("POST", f"/items/{top['id']}/image", token=ta,
                                files={"file": ("big.png", image + b"\0" * MAX_UPLOAD_BYTES, "image/png")}),
                    413, "upload over the size limit",
                    f"Image is too large. The maximum upload size is {MAX_UPLOAD_BYTES} bytes.")
        self.status(api.request("POST", f"/items/{top['id']}/image", token=ta,
                                files={"other": ("x.png", image, "image/png")}), 422, "upload without file field")
        expect_equal(hashlib.sha256(api.request("GET", uri, token=ta).body).hexdigest(),
                     hashlib.sha256(download.body).hexdigest(), "rejected uploads kept the stored image")
        replaced = api.request("POST", f"/items/{top['id']}/image", token=ta,
                               files={"file": ("tee2.png", png((10, 200, 10)), "image/png")}).json()["image_uri"]
        expect_true(replaced != uri, "replacing an image changes image_uri")
        self.ok("replace image -> new image_uri")
        self.status(api.request("DELETE", f"/items/{top['id']}/image", token=ta), 204, "DELETE image")
        self.status(api.request("GET", replaced, token=ta), 404, "GET deleted image", "Image not found")
        self.status(api.request("DELETE", f"/items/{top['id']}/image", token=ta), 404, "DELETE missing image",
                    "Image not found")
        expect_equal(api.request("GET", f"/items/{top['id']}", token=ta).json()["image_uri"], None, "image_uri cleared")

        # --- Outfit generation ----------------------------------------------------------------
        expect_equal(api.request("GET", "/items/outfits", token=tb).json(), [], "empty wardrobe generates []")
        self.ok("GET /items/outfits empty wardrobe -> []")
        tops = [top] + [self.item(ta, name=f"Top {c}", primary_color=c) for c in ("navy", "#AABBCC")]
        bottoms = [self.item(ta, name=f"Bottom {c}", category="BOTTOM", primary_color=c) for c in ("black", "khaki")]
        shoes = [self.item(ta, name=f"Shoes {c}", category="SHOES", primary_color=c) for c in ("brown", "white")]
        coat = self.item(ta, name="Coat", category="OUTERWEAR", primary_color="olive")
        generated = self.status(api.request("GET", "/items/outfits", token=ta), 200, "GET /items/outfits").json()
        expect_equal(len(generated), 10, "3 x 2 x 2 = 12 combinations, capped at 10")
        keys = [(-o["score"], o["top_id"], o["bottom_id"], o["shoes_id"]) for o in generated]
        expect_equal(keys, sorted(keys), "generation ordering")
        ids = {"TOP": {t["id"] for t in tops}, "BOTTOM": {i["id"] for i in bottoms}, "SHOES": {i["id"] for i in shoes}}
        for outfit in generated:
            expect_equal(outfit["item_ids"], [outfit["top_id"], outfit["bottom_id"], outfit["shoes_id"]], "item_ids order")
            expect_true(outfit["top_id"] in ids["TOP"] and outfit["bottom_id"] in ids["BOTTOM"]
                        and outfit["shoes_id"] in ids["SHOES"], "categories by position")
            expect_true(coat["id"] not in outfit["item_ids"], "outerwear never used")
        expect_equal(api.request("GET", "/items/outfits", token=ta).json(), generated, "generation is deterministic")
        hexes = {i["id"]: i["color_hex"] for o in generated for i in o["items"]}
        expect_equal(hexes.get(tops[2]["id"]), "#AABBCC", "color_hex for hex input")
        self.ok("generation: cap, order, categories, determinism, color_hex")

        # --- Saved outfits --------------------------------------------------------------------
        order = [shoes[0]["id"], top["id"], bottoms[0]["id"]]
        saved = self.status(api.request("POST", "/outfits", token=ta, json_body={
            "outfit_name": "  Casual Friday ", "item_ids": order}), 201, "POST /outfits").json()
        self.created.append((ta, "outfits", saved["id"]))
        expect_equal((saved["outfit_name"], saved["item_ids"]), ("Casual Friday", order), "outfit name trimmed, order kept")
        self.status(api.request("POST", "/outfits", token=ta, json_body={"outfit_name": "x", "item_ids": [top["id"]] * 2}),
                    400, "POST /outfits duplicate ids", "Duplicate item IDs are not allowed")
        self.status(api.request("POST", "/outfits", token=ta, json_body={"outfit_name": "   ", "item_ids": [top["id"]]}),
                    400, "POST /outfits whitespace name", "outfit_name is required")
        self.status(api.request("POST", "/outfits", token=tb, json_body={"outfit_name": "x", "item_ids": [top["id"]]}),
                    404, "POST /outfits with another user's item", "One or more items were not found")
        self.status(api.request("POST", "/outfits", token=ta, json_body={"outfit_name": "x", "item_ids": []}),
                    422, "POST /outfits empty item_ids")
        listed = self.status(api.request("GET", "/outfits", token=ta), 200, "GET /outfits").json()
        expect_equal(listed, [saved], "GET /outfits")
        expect_equal(api.request("GET", "/outfits", token=tb).json(), [], "other user sees no outfits")
        detail_body = self.status(api.request("GET", f"/outfits/{saved['id']}", token=ta), 200, "GET /outfits/{id}").json()
        expect_equal([i["id"] for i in detail_body["items"]], order, "outfit detail item order")
        self.status(api.request("GET", f"/outfits/{saved['id']}", token=tb), 404, "GET another user's outfit",
                    "Outfit not found")
        renamed = self.status(api.request("PATCH", f"/outfits/{saved['id']}", token=ta,
                                          json_body={"outfit_name": "Weekend"}), 200, "PATCH /outfits/{id}").json()
        expect_equal((renamed["outfit_name"], renamed["item_ids"]), ("Weekend", order), "rename keeps items")
        self.status(api.request("PATCH", f"/outfits/{saved['id']}", token=ta, json_body={"outfit_name": "  "}),
                    400, "PATCH whitespace name", "outfit_name is required")
        self.status(api.request("PATCH", f"/outfits/{saved['id']}", token=tb, json_body={"outfit_name": "x"}),
                    404, "PATCH another user's outfit", "Outfit not found")

        # Item deletion removes the item from outfits and deletes outfits left empty.
        single = self.status(api.request("POST", "/outfits", token=ta, json_body={
            "outfit_name": "Only shoes", "item_ids": [shoes[1]["id"]]}), 201, "POST single-item outfit").json()
        self.status(api.request("DELETE", f"/items/{shoes[0]['id']}", token=tb), 404, "DELETE another user's item")
        self.status(api.request("DELETE", f"/items/{shoes[0]['id']}", token=ta), 204, "DELETE item in an outfit")
        expect_equal(api.request("GET", f"/outfits/{saved['id']}", token=ta).json()["item_ids"], order[1:],
                     "deleted item removed, order kept")
        self.status(api.request("DELETE", f"/items/{shoes[1]['id']}", token=ta), 204, "DELETE an outfit's only item")
        self.status(api.request("GET", f"/outfits/{single['id']}", token=ta), 404, "outfit left empty is deleted",
                    "Outfit not found")
        self.status(api.request("DELETE", f"/outfits/{saved['id']}", token=tb), 404, "DELETE another user's outfit")
        self.status(api.request("DELETE", f"/outfits/{saved['id']}", token=ta), 204, "DELETE /outfits/{id}")
        self.status(api.request("DELETE", f"/outfits/{saved['id']}", token=ta), 404, "DELETE deleted outfit")
        expect_equal(api.request("GET", f"/items/{top['id']}", token=ta).status, 200, "deleting an outfit keeps its items")

        # --- Password change (last: it changes account a's password) ---------------------------
        new_password = "E2e-" + secrets.token_urlsafe(18)
        self.status(api.request("PATCH", "/auth/password", token=ta, json_body={
            "current_password": "Wrong-password-1", "new_password": new_password}), 401, "password: wrong current",
            "Invalid credentials")
        self.status(api.request("PATCH", "/auth/password", token=ta, json_body={
            "current_password": a["password"], "new_password": a["password"]}), 400, "password: unchanged",
            "New password must be different from current password")
        self.status(api.request("PATCH", "/auth/password", token=ta, json_body={
            "current_password": a["password"], "new_password": new_password}), 204, "PATCH /auth/password")
        self.status(api.request("POST", "/auth/login", json_body={"email": a["email"], "password": a["password"]}),
                    401, "login with the old password", "Invalid credentials")
        self.status(api.request("POST", "/auth/login", json_body={"email": a["email"], "password": new_password}),
                    200, "login with the new password")
        return self.checks

    def cleanup(self):
        problems = []
        for token, kind, ident in reversed(self.created):
            try:
                status = self.api.request("DELETE", f"/{kind}/{ident}", token=token).status
                if status not in (204, 404):
                    problems.append(f"DELETE /{kind}/{ident}: HTTP {status}")
            except Exception as exc:  # noqa: BLE001 - report every cleanup problem
                problems.append(f"DELETE /{kind}/{ident}: {exc}")
        return problems


def main(argv=None, out=print):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    args = parser.parse_args(argv)
    check = EndToEnd(Api(args.base_url), out=out)
    failure = None
    try:
        check.run()
    except (SmokeFailure, KeyError, ValueError, OSError) as exc:
        failure = f"FAIL  {type(exc).__name__}: {exc}"
    problems = check.cleanup()
    for problem in problems:
        out(f"FAIL  cleanup: {problem}")
    if failure:
        out(failure)
    if failure or problems:
        return 1
    out(f"end-to-end: {check.checks} checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
