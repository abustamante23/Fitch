#!/usr/bin/env python3
"""Create the rehearsal's persistent fixtures (standard library only).

Two users with wardrobe items in every category, several laundry statuses, uploaded images and
saved outfits with an explicit, non-sorted item order. Two items are then given legacy NULL values
directly in the database, like rows written before request validation existed:
one with NULL pattern, formality, warmth and waterproof; one with NULL status and created_at.

Returns (and can write) a description with the generated credentials. It's kept private to the
rehearsal and never uploaded as an artifact.
"""

import json
import secrets
import struct
import sys
import uuid
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # scripts/ (smoke_test)
from smoke_test import expect_equal, expect_status  # noqa: E402

ITEMS_A = [
    # key, name, category, color, pattern, formality, warmth, waterproof, image RGB or None
    ("tee", "Fixture white tee", "TOP", "white", "SOLID", 3, 4, False, (240, 240, 240)),
    ("polo", "Fixture navy polo", "TOP", "navy", "STRIPES", 6, 4, False, (20, 30, 120)),
    ("legacy_top", "Fixture legacy top", "TOP", "red", "SOLID", 5, 5, False, None),
    ("jeans", "Fixture black jeans", "BOTTOM", "black", "SOLID", 4, 6, False, (15, 15, 15)),
    ("chinos", "Fixture khaki chinos", "BOTTOM", "khaki", "SOLID", 6, 5, False, None),
    ("boots", "Fixture brown boots", "SHOES", "brown", "SOLID", 7, 7, True, (120, 70, 20)),
    ("legacy_shoes", "Fixture legacy shoes", "SHOES", "#333333", "PLAID", 8, 2, True, None),
    ("jacket", "Fixture rain jacket", "OUTERWEAR", "olive", "SOLID", 5, 8, True, (90, 100, 30)),
]
ITEMS_B = [
    ("b_top", "Fixture B top", "TOP", "teal", "SOLID", 5, 5, False, (0, 128, 128)),
    ("b_shoes", "Fixture B shoes", "SHOES", "white", "SOLID", 5, 5, False, None),
]


def png(rgb, size=16):
    raw = b"".join(b"\x00" + bytes(rgb) * size for _ in range(size))

    def chunk(kind, payload):
        body = kind + payload
        return struct.pack(">I", len(payload)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")


def _user(api, label, tag):
    email = f"fixture-{label}-{tag}@example.com"
    password = "Fx-" + secrets.token_urlsafe(18)
    expect_status(api.request("POST", "/auth/register",
                              json_body={"email": email, "display_name": f"Fixture {label.upper()}", "password": password}),
                  201, f"register fixture user {label}")
    token = expect_status(api.request("POST", "/auth/login", json_body={"email": email, "password": password}),
                          200, f"login fixture user {label}").json()["access_token"]
    return {"label": label, "email": email, "password": password}, token


def _items(api, token, specs):
    ids = {}
    for key, name, category, color, pattern, formality, warmth, waterproof, rgb in specs:
        body = {"name": name, "category": category, "primary_color": color, "pattern": pattern,
                "formality": formality, "warmth": warmth, "waterproof": waterproof}
        item = expect_status(api.request("POST", "/items", token=token, json_body=body), 201, f"create {name}").json()
        ids[key] = item["id"]
        if rgb:
            upload = api.request("POST", f"/items/{item['id']}/image", token=token,
                                 files={"file": (f"{key}.png", png(rgb), "image/png")})
            expect_status(upload, 200, f"upload image for {name}")
    return ids


def seed(api, db, tag=None, out_path=None):
    """Create the fixtures through the API, then apply the legacy NULLs through ``db``."""
    tag = tag or uuid.uuid4().hex[:8]
    user_a, token_a = _user(api, "a", tag)
    user_b, token_b = _user(api, "b", tag)
    ids = _items(api, token_a, ITEMS_A)
    ids.update(_items(api, token_b, ITEMS_B))

    for key in ("chinos",):
        expect_status(api.request("POST", f"/items/{ids[key]}/dirty", token=token_a), 200, "mark dirty")
    outfits = {}
    for key, name, order, token in (
        ("casual", "Fixture casual", ["boots", "polo", "jeans"], token_a),   # deliberately not sorted
        ("layered", "Fixture layered", ["jacket", "tee", "chinos", "boots"], token_a),
        ("b_look", "Fixture B look", ["b_shoes", "b_top"], token_b),
    ):
        created = expect_status(
            api.request("POST", "/outfits", token=token, json_body={"outfit_name": name, "item_ids": [ids[k] for k in order]}),
            201, f"save {name}").json()
        expect_equal(created["item_ids"], [ids[k] for k in order], f"{name}: item order")
        outfits[key] = created["id"]

    # Legacy NULLs, written directly as an older version or direct SQL would have.
    db.execute("UPDATE clothing_items SET pattern = NULL, formality = NULL, warmth = NULL, waterproof = NULL "
               f"WHERE id = {int(ids['legacy_shoes'])}")
    db.execute(f"UPDATE clothing_items SET status = NULL, created_at = NULL WHERE id = {int(ids['legacy_top'])}")

    fixtures = {"tag": tag, "users": [user_a, user_b], "item_ids": ids, "outfit_ids": outfits}
    if out_path:
        Path(out_path).write_text(json.dumps(fixtures, indent=1), encoding="utf-8")
    return fixtures
