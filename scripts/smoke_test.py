#!/usr/bin/env python3
"""Smoke test for a deployed Fitch API (README "Production smoke test").

Runs with the Python standard library only. It logs in as two dedicated smoke-test accounts,
creates, checks and deletes its own wardrobe data, and exits non-zero on the first check whose
HTTP status or returned data doesn't match exactly.

    python3 scripts/smoke_test.py --register    # once: create the two smoke-test accounts
    python3 scripts/smoke_test.py               # after every deployment

Credentials come from FITCH_SMOKE_EMAIL / FITCH_SMOKE_PASSWORD and FITCH_SMOKE_EMAIL_2 /
FITCH_SMOKE_PASSWORD_2, or are prompted for (passwords without echo). They're sent only to the
API as JSON, and never printed. The base URL defaults to https://api.fitch.live; TLS
certificates are always verified.

Exit codes: 0 every check passed, 1 a check failed, 2 configuration or connection error.
Cleanup of the script's own data runs even after a failure; a cleanup problem also exits 1.
"""

import argparse
import getpass
import json
import os
import struct
import sys
import urllib.error
import urllib.request
import uuid
import zlib

DEFAULT_BASE_URL = "https://api.fitch.live"
NAME_PREFIX = "smoke-test"
TIMEOUT_SECONDS = 30


class SmokeFailure(Exception):
    """A check failed: wrong status code or wrong data."""


class Response:
    def __init__(self, status, headers, body):
        self.status = status
        self.headers = headers
        self.body = body

    def json(self):
        return json.loads(self.body.decode("utf-8"))


class Api:
    def __init__(self, base_url, timeout=TIMEOUT_SECONDS):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def request(self, method, path, token=None, json_body=None, files=None):
        headers = {"Accept": "application/json"}
        data = None
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if json_body is not None:
            data = json.dumps(json_body).encode("utf-8")  # safe for any characters in values
            headers["Content-Type"] = "application/json"
        if files is not None:
            data, headers["Content-Type"] = multipart(files)
        req = urllib.request.Request(self.base_url + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return Response(resp.status, resp.headers, resp.read())
        except urllib.error.HTTPError as exc:
            return Response(exc.code, exc.headers, exc.read())


def multipart(files):
    """Encode {field: (filename, bytes, content_type)} as multipart/form-data."""
    boundary = uuid.uuid4().hex
    parts = []
    for field, (filename, content, content_type) in files.items():
        parts.append(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'
            f"Content-Type: {content_type}\r\n\r\n".encode("ascii") + content + b"\r\n"
        )
    parts.append(f"--{boundary}--\r\n".encode("ascii"))
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def tiny_png():
    """A valid 8x8 PNG built in memory, so no file is ever written."""
    raw = b"".join(b"\x00" + bytes((200, 30, 30)) * 8 for _ in range(8))

    def chunk(kind, payload):
        body = kind + payload
        return struct.pack(">I", len(payload)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", 8, 8, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def expect_status(response, expected, what):
    if response.status != expected:
        raise SmokeFailure(f"{what}: expected HTTP {expected}, got HTTP {response.status}")
    return response


def expect_equal(actual, expected, what):
    if actual != expected:
        raise SmokeFailure(f"{what}: expected {expected!r}, got {actual!r}")


def expect_true(condition, what):
    if not condition:
        raise SmokeFailure(what)


class Smoke:
    def __init__(self, api, account_a, account_b, out=print):
        self.api = api
        self.a = account_a
        self.b = account_b
        self.out = out
        self.run_tag = f"{NAME_PREFIX} {uuid.uuid4().hex[:8]}"
        self.items = []  # ids created by this run, deleted in cleanup if still present
        self.outfit = None

    def ok(self, what):
        self.out(f"ok    {what}")

    def login(self, account, label):
        response = expect_status(
            self.api.request("POST", "/auth/login", json_body={"email": account[0], "password": account[1]}),
            200, f"login as smoke account {label}",
        )
        body = response.json()
        expect_equal(body.get("token_type"), "bearer", f"login {label}: token_type")
        expect_true(bool(body.get("access_token")), f"login {label}: no access_token")
        self.ok(f"login as smoke account {label}")
        return body["access_token"]

    def run(self):
        api = self.api
        health = expect_status(api.request("GET", "/health"), 200, "GET /health")
        expect_equal(health.json(), {"status": "ok"}, "GET /health body")
        self.ok("GET /health 200 {\"status\": \"ok\"}")
        expect_status(api.request("GET", "/auth/me"), 401, "GET /auth/me without a token")
        self.ok("GET /auth/me without a token: 401")

        a = self.login(self.a, "A")
        b = self.login(self.b, "B")
        me_a = expect_status(api.request("GET", "/auth/me", token=a), 200, "GET /auth/me as A").json()
        me_b = expect_status(api.request("GET", "/auth/me", token=b), 200, "GET /auth/me as B").json()
        expect_equal(me_a["email"], self.a[0].strip().lower(), "GET /auth/me as A: email")
        expect_equal(me_b["email"], self.b[0].strip().lower(), "GET /auth/me as B: email")
        expect_true(me_a["id"] != me_b["id"], "smoke accounts A and B must be different users")
        self.ok("both accounts authenticated as the expected, distinct users")

        self.remove_leftovers(a)

        specs = [("top", "TOP", "black"), ("bottom", "BOTTOM", "#333333"), ("shoes", "SHOES", "white")]
        ids = {}
        for label, category, color in specs:
            payload = {"name": f"{self.run_tag} {label}", "category": category, "primary_color": color}
            item = expect_status(api.request("POST", "/items", token=a, json_body=payload), 201, f"create {label}").json()
            self.items.append(item["id"])
            ids[label] = item["id"]
            for field, value in [("name", payload["name"]), ("category", category), ("primary_color", color),
                                 ("pattern", "SOLID"), ("formality", 5), ("status", "CLEAN"), ("image_uri", None)]:
                expect_equal(item[field], value, f"created {label}: {field}")
        self.ok("created a top, a bottom and shoes with the expected fields")
        top, bottom, shoes = ids["top"], ids["bottom"], ids["shoes"]

        update = {"name": f"{self.run_tag} top updated", "category": "TOP", "primary_color": "navy", "formality": 6}
        updated = expect_status(api.request("PUT", f"/items/{top}", token=a, json_body=update), 200, "update top").json()
        stored = expect_status(api.request("GET", f"/items/{top}", token=a), 200, "read top back").json()
        for field in ("name", "primary_color", "formality"):
            expect_equal(updated[field], update[field], f"updated top: {field}")
            expect_equal(stored[field], update[field], f"stored top: {field}")
        self.ok("update is returned and stored")

        clean = expect_status(api.request("GET", "/items?status=CLEAN", token=a), 200, "list clean items").json()
        expect_true({top, bottom, shoes} <= {item["id"] for item in clean}, "clean-item list is missing created items")
        self.ok("clean-item list contains the created items")
        expect_status(api.request("GET", f"/items/{top}", token=b), 404, "user B reading user A's item")
        self.ok("user B can't read user A's item: 404")

        upload = expect_status(
            api.request("POST", f"/items/{top}/image", token=a, files={"file": ("smoke.png", tiny_png(), "image/png")}),
            200, "upload image",
        ).json()
        expect_equal(upload["item_id"], top, "upload image: item_id")
        image_uri = upload["image_uri"]
        expect_true(image_uri.startswith(f"/items/{top}/image?v="), f"upload image: unexpected image_uri {image_uri!r}")
        image = expect_status(api.request("GET", image_uri, token=a), 200, "download image as owner")
        expect_equal(image.headers.get("Content-Type"), "image/png", "download image: content type")
        expect_status(api.request("GET", image_uri), 401, "download image without a token")
        expect_status(api.request("GET", image_uri, token=b), 404, "user B downloading user A's image")
        self.ok("image: owner 200, no token 401, other user 404")

        generated = expect_status(api.request("GET", "/items/outfits", token=a), 200, "generate outfits").json()
        expect_equal([o["item_ids"] for o in generated], [[top, bottom, shoes]], "generated recommendations")
        expect_equal([i["id"] for i in generated[0]["items"]], [top, bottom, shoes], "generated recommendation items")
        self.ok("generation returns exactly the expected recommendation")

        saved = expect_status(
            api.request("POST", "/outfits", token=a, json_body={"outfit_name": f"{self.run_tag} outfit",
                                                                "item_ids": generated[0]["item_ids"]}),
            201, "save outfit",
        ).json()
        self.outfit = saved["id"]
        expect_equal(saved["item_ids"], [top, bottom, shoes], "saved outfit: item_ids")
        detail = expect_status(api.request("GET", f"/outfits/{self.outfit}", token=a), 200, "read saved outfit").json()
        expect_equal(detail["item_ids"], [top, bottom, shoes], "saved outfit detail: item_ids")
        expect_equal([i["id"] for i in detail["items"]], [top, bottom, shoes], "saved outfit detail: items")
        expect_status(api.request("GET", f"/outfits/{self.outfit}", token=b), 404, "user B reading user A's outfit")
        self.ok("outfit saved and read back; user B gets 404")

        expect_status(api.request("DELETE", f"/items/{top}", token=a), 204, "delete top")
        remaining = expect_status(api.request("GET", f"/outfits/{self.outfit}", token=a), 200, "outfit after deleting top").json()
        expect_equal(remaining["item_ids"], [bottom, shoes], "outfit after deleting top: item_ids")
        expect_status(api.request("GET", image_uri, token=a), 404, "image after deleting its item")
        for label, item_id in (("bottom", bottom), ("shoes", shoes)):
            expect_status(api.request("DELETE", f"/items/{item_id}", token=a), 204, f"delete {label}")
        expect_status(api.request("GET", f"/outfits/{self.outfit}", token=a), 404, "outfit after deleting its last item")
        outfits = expect_status(api.request("GET", "/outfits", token=a), 200, "list outfits").json()
        expect_true(self.outfit not in [o["id"] for o in outfits], "deleted outfit is still listed")
        items = expect_status(api.request("GET", "/items", token=a), 200, "list items").json()
        expect_true(not {top, bottom, shoes} & {i["id"] for i in items}, "deleted items are still listed")
        self.ok("deletion: outfit keeps remaining items, is removed with its last item; image removed")

    def remove_leftovers(self, token):
        """Delete smoke-test data left by an earlier interrupted run (only names starting with the prefix)."""
        items = expect_status(self.api.request("GET", "/items", token=token), 200, "list items before the run").json()
        foreign = [i for i in items if not i["name"].startswith(NAME_PREFIX)]
        expect_true(not foreign, "smoke account A has items that aren't smoke-test data; use a dedicated account")
        for item in items:
            expect_status(self.api.request("DELETE", f"/items/{item['id']}", token=token), 204, "delete leftover item")
        for outfit in expect_status(self.api.request("GET", "/outfits", token=token), 200, "list outfits").json():
            if outfit["outfit_name"].startswith(NAME_PREFIX):
                expect_status(self.api.request("DELETE", f"/outfits/{outfit['id']}", token=token), 204, "delete leftover outfit")
        if items:
            self.ok(f"removed {len(items)} leftover smoke-test item(s)")

    def cleanup(self):
        """Delete whatever this run created and still exists. Returns a list of problems.

        Never raises: every request is attempted independently, and each failure (HTTP status,
        connection error, anything else) is recorded and the remaining deletions still run.
        Messages contain only paths, statuses and error text, never credentials or tokens.
        """
        problems = []
        try:
            token = self.login(self.a, "A (cleanup)")
        except Exception as exc:  # noqa: BLE001 - report, never raise from cleanup
            return [f"cleanup: login failed ({type(exc).__name__}: {exc}); created data may remain"]
        targets = [f"/items/{item_id}" for item_id in self.items]
        if self.outfit is not None:
            targets.append(f"/outfits/{self.outfit}")
        for path in targets:
            try:
                status = self.api.request("DELETE", path, token=token).status
            except Exception as exc:  # noqa: BLE001 - record and continue with the next one
                problems.append(f"cleanup: DELETE {path} failed ({type(exc).__name__}: {exc})")
                continue
            if status not in (204, 404):
                problems.append(f"cleanup: DELETE {path} returned HTTP {status}")
        return problems


def credentials(number):
    from_environment = {
        1: (os.environ.get("FITCH_SMOKE_EMAIL"), os.environ.get("FITCH_SMOKE_PASSWORD")),
        2: (os.environ.get("FITCH_SMOKE_EMAIL_2"), os.environ.get("FITCH_SMOKE_PASSWORD_2")),
    }[number]
    email = from_environment[0] or input(f"Smoke account {number} email: ").strip()
    password = from_environment[1] or getpass.getpass(f"Smoke account {number} password: ")
    if not email or not password:
        raise ValueError(f"smoke account {number}: email and password are required")
    return email, password


def register(api, accounts, out=print):
    for number, (email, password) in enumerate(accounts, 1):
        response = api.request("POST", "/auth/register",
                               json_body={"email": email, "display_name": f"Smoke test {number}", "password": password})
        if response.status == 409:
            out(f"ok    smoke account {number} already exists")
        else:
            expect_status(response, 201, f"register smoke account {number}")
            out(f"ok    registered smoke account {number}")


def main(argv=None, out=print, err=None):
    err = err or (lambda message: print(message, file=sys.stderr))
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--register", action="store_true", help="create the two smoke-test accounts, then exit")
    args = parser.parse_args(argv)
    api = Api(args.base_url)
    try:
        accounts = [credentials(1), credentials(2)]
        if accounts[0][0].strip().lower() == accounts[1][0].strip().lower():
            raise ValueError("the two smoke-test accounts must be different")
    except (ValueError, EOFError) as exc:
        err(f"ERROR {exc}")
        return 2
    if args.register:
        try:
            register(api, accounts, out)
            return 0
        except SmokeFailure as exc:
            err(f"FAIL  {exc}")
            return 1
        except (urllib.error.URLError, OSError) as exc:
            err(f"ERROR cannot reach {args.base_url}: {exc}")
            return 2

    smoke = Smoke(api, accounts[0], accounts[1], out)
    failure, code = None, 0
    try:
        smoke.run()
    except SmokeFailure as exc:
        failure, code = f"FAIL  {exc}", 1
    except (urllib.error.URLError, OSError) as exc:
        failure, code = f"ERROR cannot reach {args.base_url}: {exc}", 2
    except Exception as exc:  # noqa: BLE001 - e.g. an unexpected response body; cleanup must still run
        failure, code = f"ERROR unexpected {type(exc).__name__}: {exc}", 2
    problems = smoke.cleanup()  # always runs, never raises
    if failure:
        err(failure)  # the original failure is reported first, before any cleanup problems
    for problem in problems:
        err(f"FAIL  {problem}")
    if failure:
        return code
    if problems:
        return 1  # the checks passed, but the run isn't clean: no PASS
    out(f"PASS  all smoke checks against {args.base_url}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
