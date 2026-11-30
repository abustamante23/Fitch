#!/usr/bin/env python3
"""Canonical snapshots of the rehearsal's persistent fixtures, and their comparison.

A snapshot has three independent parts, each covering only the fixture users' data (smoke-test,
end-to-end and benchmark accounts never affect it):

- ``db``: the fixture users (never password hashes), their clothing_items (every column,
  including NULLs and image keys), outfits, outfit_items (ordered), row counts and the Alembic
  revision. Read with ``row_to_json`` so values and NULLs are exact.
- ``images``: SHA-256 of every fixture image file, by storage key, read from the image volume.
- ``api``: what the API returns to each fixture user (items, outfits, outfit details) and the
  SHA-256 of every image downloaded with the owner's token.

Standard library only. Database access goes through a runner object with ``rows(sql)`` and
``execute(sql)``; the rehearsal uses ``PsqlRunner`` (docker compose exec), the tests use their own.
"""

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # scripts/ (smoke_test)
from smoke_test import expect_status  # noqa: E402


class PsqlRunner:
    """Runs SQL in the Compose ``db`` service with psql (the rehearsal's deployment checkout)."""

    def __init__(self, compose_dir, env=None):
        self.compose_dir, self.env = str(compose_dir), env

    def _psql(self, sql):
        completed = subprocess.run(
            ["docker", "compose", "exec", "-T", "db", "psql", "-U", "fitch", "-d", "fitch",
             "-v", "ON_ERROR_STOP=1", "-At", "-c", sql],
            cwd=self.compose_dir, env=self.env, capture_output=True, text=True, timeout=120,
        )
        if completed.returncode != 0:
            raise RuntimeError(f"psql failed: {completed.stderr.strip()[:500]}")
        return completed.stdout

    def rows(self, sql):
        out = self._psql(f"SELECT row_to_json(t)::text FROM ({sql}) t")
        return [json.loads(line) for line in out.splitlines() if line.strip()]

    def execute(self, sql):
        self._psql(sql)


class VolumeImageReader:
    """SHA-256 of files in a Docker volume, read in a throwaway container (postgres:16 has sha256sum)."""

    def __init__(self, volume):
        self.volume = volume

    def hashes(self, keys):
        if not keys:
            return {}
        completed = subprocess.run(
            ["docker", "run", "--rm", "-v", f"{self.volume}:/data:ro", "--entrypoint", "sh", "postgres:16",
             "-c", 'cd /data && for k in "$@"; do if [ -f "$k" ]; then sha256sum -- "$k"; else echo "MISSING  $k"; fi; done',
             "sh", *keys],
            capture_output=True, text=True, timeout=180,
        )
        if completed.returncode != 0:
            raise RuntimeError(f"reading image volume failed: {completed.stderr.strip()[:500]}")
        return _parse_hashes(completed.stdout)

    def inventory(self):
        """Every entry in the volume, including its root ("."): type, mode, owner, and SHA-256 for files."""
        script = ("cd /data && find . -printf '%y %m %U %G %p\\n' && echo '--' && "
                  "find . -mindepth 1 -type f -printf '%P\\0' | xargs -0 -r sha256sum --")
        completed = subprocess.run(
            ["docker", "run", "--rm", "-v", f"{self.volume}:/data:ro", "--entrypoint", "sh", "postgres:16", "-c", script],
            capture_output=True, text=True, timeout=300,
        )
        if completed.returncode != 0:
            raise RuntimeError(f"reading image volume failed: {completed.stderr.strip()[:500]}")
        return parse_inventory(completed.stdout)


def parse_inventory(text):
    lines = text.splitlines()
    if "--" not in lines:
        raise ValueError("volume inventory without its separator line")
    split = lines.index("--")
    sums_text = "\n".join(lines[split + 1:])
    inventory = {}
    for line in lines[:split]:
        kind, mode, uid, gid, path = line.split(" ", 4)
        path = path[2:] if path.startswith("./") else path  # "./name" -> "name"; the root stays "."
        inventory[path] = {"type": kind, "mode": mode, "uid": uid, "gid": gid}
    for path, digest in _parse_hashes(sums_text).items():
        inventory[path]["sha256"] = digest
    return dict(sorted(inventory.items()))


class DirectoryImageReader:
    """SHA-256 of files in a local directory (tests)."""

    def __init__(self, directory):
        self.directory = Path(directory)

    def hashes(self, keys):
        result = {}
        for key in keys:
            path = self.directory / key
            result[key] = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else "MISSING"
        return result

    def inventory(self):
        inventory = {}
        for path in sorted(self.directory.rglob("*")):
            entry = {"type": "f" if path.is_file() else "d", "mode": oct(path.stat().st_mode & 0o7777)[2:]}
            if path.is_file():
                entry["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
            inventory[path.relative_to(self.directory).as_posix()] = entry
        return inventory


# Every application table, in a deterministic order, and the column each is ordered by.
FULL_TABLES = (("alembic_version", "version_num"), ("users", "id"), ("clothing_items", "id"), ("outfits", "id"),
               ("outfit_items", "id"))


def full_state(runner, reader):
    """The complete database (every row and column of every application table) and the complete
    image volume. It contains password hashes: keep it on the runner, report only ``describe``."""
    return {
        "db": {table: runner.rows(f"SELECT * FROM {table} ORDER BY {key}") for table, key in FULL_TABLES},
        "volume": reader.inventory(),
    }


def describe(state):
    """A sanitized description of a full state: row and file counts, and a SHA-256 fingerprint."""
    canonical = json.dumps(state, sort_keys=True, default=str, separators=(",", ":")).encode("utf-8")
    return {
        "rows": {table: len(rows) for table, rows in state["db"].items()},
        "files": sum(1 for entry in state["volume"].values() if entry["type"] == "f"),
        "fingerprint": hashlib.sha256(canonical).hexdigest(),
    }


def _parse_hashes(text):
    result = {}
    for line in text.splitlines():
        match = re.match(r"^(\S+) [ *](.+)$", line)  # "<hash>  name" or "<hash> *name"
        if match:
            result[match.group(2)] = match.group(1)
    return result


def _ids(values):
    return ",".join(str(int(v)) for v in values) or "NULL"


def _literals(values):
    return ",".join("'" + str(v).replace("'", "''") + "'" for v in values) or "NULL"


def db_snapshot(runner, emails):
    users = runner.rows(
        "SELECT id, email, display_name, created_at, updated_at FROM users "
        f"WHERE email IN ({_literals(emails)}) ORDER BY id"
    )
    user_ids = [u["id"] for u in users]
    items = runner.rows(f"SELECT * FROM clothing_items WHERE user_id IN ({_ids(user_ids)}) ORDER BY id")
    outfits = runner.rows(f"SELECT * FROM outfits WHERE user_id IN ({_ids(user_ids)}) ORDER BY id")
    links = runner.rows(
        "SELECT oi.* FROM outfit_items oi JOIN outfits o ON o.id = oi.outfit_id "
        f"WHERE o.user_id IN ({_ids(user_ids)}) ORDER BY oi.outfit_id, oi.display_order, oi.id"
    )
    revision = runner.rows("SELECT version_num FROM alembic_version")
    return {
        "revision": [r["version_num"] for r in revision],
        "users": users,
        "items": items,
        "outfits": outfits,
        "outfit_items": links,
        "counts": {"users": len(users), "items": len(items), "outfits": len(outfits), "outfit_items": len(links)},
    }


def image_snapshot(runner, reader, emails):
    keys = sorted(
        row["image_key"]
        for row in runner.rows(
            "SELECT c.image_key FROM clothing_items c JOIN users u ON u.id = c.user_id "
            f"WHERE u.email IN ({_literals(emails)}) AND c.image_key IS NOT NULL"
        )
    )
    return reader.hashes(keys)


def api_snapshot(api, accounts):
    snapshot = {}
    for email, password in accounts:
        login = expect_status(api.request("POST", "/auth/login", json_body={"email": email, "password": password}),
                              200, f"login {email}")
        token = login.json()["access_token"]
        items = expect_status(api.request("GET", "/items", token=token), 200, "GET /items").json()
        outfits = expect_status(api.request("GET", "/outfits", token=token), 200, "GET /outfits").json()
        details = [
            expect_status(api.request("GET", f"/outfits/{o['id']}", token=token), 200, "GET /outfits/{id}").json()
            for o in outfits
        ]
        images = {}
        for item in items:
            if item["image_uri"]:
                image = expect_status(api.request("GET", item["image_uri"], token=token), 200, "GET image")
                images[str(item["id"])] = hashlib.sha256(image.body).hexdigest()
        snapshot[email] = {"items": sorted(items, key=lambda i: i["id"]), "outfits": outfits,
                           "outfit_details": details, "image_sha256": images}
    return snapshot


def snapshot(fixtures, runner=None, reader=None, api=None, parts=("db", "images", "api")):
    """Take the requested parts of a fixture snapshot. ``fixtures`` comes from seed_fixtures."""
    emails = [u["email"] for u in fixtures["users"]]
    result = {}
    if "db" in parts:
        result["db"] = db_snapshot(runner, emails)
    if "images" in parts:
        result["images"] = image_snapshot(runner, reader, emails)
    if "api" in parts:
        result["api"] = api_snapshot(api, [(u["email"], u["password"]) for u in fixtures["users"]])
    return result


def differences(expected, actual, path="", limit=50, values=True):
    """Paths where two snapshots differ (only the parts present in ``expected``).

    With ``values=False`` the messages name only the path, never the values (full states contain
    password hashes)."""
    found = []

    def walk(a, b, where):
        if len(found) >= limit:
            return
        if isinstance(a, dict) and isinstance(b, dict):
            for key in sorted(set(a) | set(b)):
                if key not in a or key not in b:
                    found.append(f"{where}/{key}: {'missing' if key not in b else 'unexpected'}")
                else:
                    walk(a[key], b[key], f"{where}/{key}")
        elif isinstance(a, list) and isinstance(b, list):
            if len(a) != len(b):
                found.append(f"{where}: {len(a)} entries expected, {len(b)} found")
            for index, (x, y) in enumerate(zip(a, b)):
                walk(x, y, f"{where}[{index}]")
        elif a != b:
            found.append(f"{where}: {a!r} != {b!r}" if values else f"{where}: differs")

    walk(expected, {k: actual.get(k) for k in expected}, path)
    return found


if __name__ == "__main__":  # compare two saved snapshots: verify_fixtures.py expected.json actual.json
    a, b = (json.loads(Path(p).read_text(encoding="utf-8")) for p in sys.argv[1:3])
    diff = differences(a, b)
    print("\n".join(diff) or "snapshots match")
    sys.exit(1 if diff else 0)
