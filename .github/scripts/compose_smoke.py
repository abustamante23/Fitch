"""End-to-end smoke test for the Docker Compose stack, used by .github/workflows/backend-validation.yml.

Talks to a disposable API on http://127.0.0.1:8000 that CI started with throwaway credentials
and volumes. Never point it at production.

    python compose_smoke.py upload --state smoke.json   # before the api container is recreated
    python compose_smoke.py verify --state smoke.json   # after it is recreated

Exits non-zero on the first failed check.
"""
import argparse
import hashlib
import io
import json
import os
import secrets
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import httpx
from PIL import Image

BASE_URL = os.environ.get("SMOKE_BASE_URL", "http://127.0.0.1:8000")
ITEM = {"name": "CI Tee", "category": "TOP", "primary_color": "#2F6FED"}
CONCURRENT_UPLOADS = 8


def check(condition, message):
    if not condition:
        print(f"FAIL: {message}", file=sys.stderr)
        sys.exit(1)
    print(f"ok: {message}")


def jpeg(color, size=(320, 240)):
    exif = Image.Exif()
    exif[0x010F] = "CiCamera"
    exif[0x8825] = {1: "N", 2: (28.0, 36.0, 0.0), 3: "W", 4: (81.0, 12.0, 0.0)}  # GPS
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, format="JPEG", exif=exif.tobytes())
    return buffer.getvalue()


def login(client, email, password):
    response = client.post("/auth/login", json={"email": email, "password": password})
    check(response.status_code == 200, f"login returns 200 (got {response.status_code})")
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def upload(client, headers, item_id, data):
    return client.post(f"/items/{item_id}/image", files={"file": ("phone.jpg", data, "image/jpeg")}, headers=headers)


def stored_files():
    """Entries in the api container's image volume (read through the container, not the host)."""
    script = "import os; print('\\n'.join(sorted(os.listdir('/data/images'))))"
    result = subprocess.run(
        ["docker", "compose", "exec", "-T", "api", "python", "-c", script],
        capture_output=True,
        text=True,
        check=True,
    )
    return [line for line in result.stdout.splitlines() if line]


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def do_upload(state_path):
    email = f"ci-{secrets.token_hex(6)}@example.com"
    password = secrets.token_urlsafe(18)
    with httpx.Client(base_url=BASE_URL, timeout=30) as client:
        check(client.get("/health").status_code == 200, "/health returns 200")

        response = client.post("/auth/register", json={"email": email, "password": password, "display_name": "CI"})
        check(response.status_code == 201, f"register returns 201 (got {response.status_code})")
        headers = login(client, email, password)

        item_id = client.post("/items", json=ITEM, headers=headers).json()["id"]
        response = upload(client, headers, item_id, jpeg((200, 30, 30)))
        check(response.status_code == 200, f"upload returns 200 (got {response.status_code}: {response.text})")
        image_uri = response.json()["image_uri"]
        check(image_uri.startswith(f"/items/{item_id}/image?v="), f"image_uri is relative: {image_uri}")

        image = client.get(image_uri, headers=headers)
        check(image.status_code == 200, "uploaded image is served")
        check(image.headers["content-type"] == "image/jpeg", "content type is image/jpeg")
        check(b"CiCamera" not in image.content, "EXIF metadata was stripped")
        check(client.get(image_uri).status_code == 401, "image requires authentication")

        # Concurrent replacements against PostgreSQL row locks: exactly one file may remain.
        race_item = client.post("/items", json={**ITEM, "name": "Race"}, headers=headers).json()["id"]
        with ThreadPoolExecutor(max_workers=CONCURRENT_UPLOADS) as pool:
            statuses = list(
                pool.map(lambda i: upload(client, headers, race_item, jpeg((i * 30, 90, 90))).status_code,
                         range(CONCURRENT_UPLOADS))
            )
        check(set(statuses) <= {200, 409} and 200 in statuses, f"concurrent uploads succeed or ask to retry: {statuses}")
        check(client.get(f"/items/{race_item}/image", headers=headers).status_code == 200, "race item image is served")

        files = stored_files()
        check(len(files) == 2, f"volume holds exactly one file per item, no orphans or temp files: {files}")

        cleanup = subprocess.run(
            ["docker", "compose", "exec", "-T", "api", "python", "-m", "backend.image_cleanup", "--min-age-minutes", "0"],
            capture_output=True,
            text=True,
        )
        print(cleanup.stdout)
        check(cleanup.returncode == 0, f"cleanup command reports nothing to fix (exit {cleanup.returncode})")

    state = {"email": email, "password": password, "item_id": item_id, "image_uri": image_uri,
             "sha256": sha256(image.content), "files": files}
    with open(state_path, "w", encoding="utf-8") as handle:
        json.dump(state, handle)


def do_verify(state_path):
    with open(state_path, encoding="utf-8") as handle:
        state = json.load(handle)
    with httpx.Client(base_url=BASE_URL, timeout=30) as client:
        check(client.get("/health").status_code == 200, "/health returns 200 after recreate")
        headers = login(client, state["email"], state["password"])

        items = {item["id"]: item for item in client.get("/items", headers=headers).json()}
        check(items[state["item_id"]]["image_uri"] == state["image_uri"], "image_uri is unchanged after recreate")

        image = client.get(state["image_uri"], headers=headers)
        check(image.status_code == 200, "image is still served after the api container was recreated")
        check(sha256(image.content) == state["sha256"], "image bytes are identical after recreate")
        check(stored_files() == state["files"], "volume contents are unchanged after recreate")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=["upload", "verify"])
    parser.add_argument("--state", required=True)
    args = parser.parse_args()
    (do_upload if args.phase == "upload" else do_verify)(args.state)


if __name__ == "__main__":
    main()
