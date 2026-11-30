#!/usr/bin/env python3
"""Disposable end-to-end release rehearsal (#15 phase 2). Runs ONLY on a throwaway Docker host.

Used by .github/workflows/release-rehearsal.yml. It runs the README's marked procedures (through
run_procedure.py, from the fixed harness copy of the candidate README) against a deployment
checkout in ~/Fitch, a disposable Compose project (COMPOSE_PROJECT_NAME) and the runner user's
crontab, in this order:

  1. deploy N (baseline); seed persistent fixtures; register smoke accounts; install test cron
  2. persistence: restart, removal without volumes, recreation (db and api)
  3. normal release N -> N+1, then end-to-end checks, the smoke test and the docs/api.md walkthrough
  4. schema-changing release N+1 -> N+2, rollback refused (negative D), failed-release recovery
  5. failing migration N+1 -> N+2-broken (negative E), rollback without restore
  6. standalone backup, resume, fixture changes, standalone restore steps 1-7
  7. negative A (checksum mismatch), B (corrupted dump), C (missing referenced image)
  8. performance benchmark under a 1 CPU / 2 GiB limit

N+2 and N+2-broken are synthetic commits created here with git plumbing (never pushed, and the
deployment checkout's working tree isn't touched to create them).

It refuses to run unless REHEARSAL_DISPOSABLE_HOST=yes, and refuses to reuse an existing ~/Fitch,
~/fitch-releases or crontab. Everything it writes for upload goes to --results, and only
sanitized text is written there: never .env values, dumps, password hashes or tokens.
"""

import argparse
import hashlib
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import traceback
from contextlib import contextmanager
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))
import e2e_check  # noqa: E402
import perf_benchmark  # noqa: E402
import run_procedure  # noqa: E402
import seed_fixtures  # noqa: E402
import verify_fixtures  # noqa: E402
from smoke_test import Api, expect_status  # noqa: E402

BASE_URL = "http://127.0.0.1:8000"
PHASE1_COMMIT = "ae6604c"  # legacy NULL responses (#15 phase 1); the baseline must contain it
REF_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,199}$")
SHA_PATTERN = re.compile(r"^[0-9a-f]{40}$")
IMAGE_KEY_PATTERN = re.compile(r"^[0-9a-f]{32}\.(jpg|png|webp)$")
CRON_UNRELATED = "17 3 * * * /bin/true fitch-rehearsal-unrelated-entry"
CRON_CLEANUP = ("30 4 * * * cd /nonexistent-fitch-rehearsal && "
                "docker compose run --rm api python -m backend.image_cleanup --delete")
SYNTHETIC_IDENTITY = {"GIT_AUTHOR_NAME": "Fitch release rehearsal", "GIT_AUTHOR_EMAIL": "rehearsal@example.invalid",
                      "GIT_COMMITTER_NAME": "Fitch release rehearsal", "GIT_COMMITTER_EMAIL": "rehearsal@example.invalid"}
MODEL_ANCHOR = "    notes = Column(String, nullable=True)\n"


class RehearsalFailure(Exception):
    """A rehearsal check failed."""


PROJECT_PATTERN = re.compile(r"^fitch-rehearsal-[0-9]+-[0-9]+$")


class Ownership:
    """What this run created, recorded BEFORE each resource is created, so cleanup removes only those.

    Every claim is made after the preflight has verified the resource didn't exist. A resource that
    existed before the run (e.g. a ~/Fitch the preflight refused) is never claimed, so never removed.
    """

    FLAGS = ("verified", "home_fitch", "releases", "crontab", "work", "secrets_file")
    LISTS = ("staging_volumes", "image_tags", "image_ids")

    def __init__(self, path, project=None, create=False):
        self.path = Path(path)
        if create:
            self.data = {"project": project, **{f: False for f in self.FLAGS}, **{k: [] for k in self.LISTS}}
            with open(self.path, "x", encoding="utf-8") as handle:  # never reuse another run's record
                json.dump(self.data, handle)
        else:
            self.data = json.loads(self.path.read_text(encoding="utf-8"))

    def claim(self, key, value=None):
        if key in self.LISTS:
            if value not in self.data[key]:
                self.data[key].append(value)
        else:
            self.data[key] = True
            if value is not None:  # the path of an owned file or directory
                self.data[f"{key}_path"] = str(value)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data), encoding="utf-8")
        os.replace(tmp, self.path)

    def owns(self, key):
        return bool(self.data.get(key))


def _run_command(args):
    done = subprocess.run(args, capture_output=True, text=True, timeout=300)
    return done.returncode, done.stdout


def cleanup(ownership_path, home=None, run=_run_command):
    """Remove only what the ownership record says this run created. Returns a list of problems.

    Compose resources are removed by their project label only when the record is "verified" (the
    preflight confirmed the disposable host and that the project had no resources) and the project
    name is a rehearsal project name.
    """
    home = Path(home or Path.home())
    path = Path(ownership_path)
    if not path.is_file():
        return ["no ownership record: nothing was removed"]
    own = Ownership(path)
    project = own.data.get("project") or ""
    problems = []
    if own.owns("verified") and PROJECT_PATTERN.match(project):
        label = f"label=com.docker.compose.project={project}"
        for kind, list_args, remove in (
            ("container", ["docker", "ps", "--all", "--quiet", "--filter", label], ["docker", "rm", "--force"]),
            ("volume", ["docker", "volume", "ls", "--quiet", "--filter", label], ["docker", "volume", "rm", "--force"]),
            ("network", ["docker", "network", "ls", "--quiet", "--filter", label], ["docker", "network", "rm"]),
        ):
            code, out = run(list_args)
            ids = out.split() if code == 0 else []
            if ids and run(remove + ids)[0] != 0:
                problems.append(f"could not remove {kind}s of {project}")
        for volume in own.data["staging_volumes"]:
            if volume.startswith(f"{project}_image_restore_"):
                run(["docker", "volume", "rm", "--force", volume])
        for image in own.data["image_tags"] + own.data["image_ids"]:
            run(["docker", "image", "rm", "--force", image])
    if own.owns("crontab"):
        run(["crontab", "-r"])
    for key, target in (("home_fitch", home / "Fitch"), ("releases", home / "fitch-releases")):
        if own.owns(key) and target.exists():
            shutil.rmtree(target, onerror=_force_writable)
    for key in ("work", "secrets_file"):
        target = own.data.get(f"{key}_path")
        if own.owns(key) and target and Path(target).exists():
            if Path(target).is_dir():
                shutil.rmtree(target, onerror=_force_writable)
            else:
                Path(target).unlink()
    # Verify: nothing this run owned is left.
    if own.owns("verified") and PROJECT_PATTERN.match(project):
        for list_args in (["docker", "ps", "--all", "--quiet", "--filter", f"label=com.docker.compose.project={project}"],
                          ["docker", "volume", "ls", "--quiet", "--filter", f"label=com.docker.compose.project={project}"],
                          ["docker", "volume", "ls", "--quiet", "--filter", f"name=^{project}_"]):
            code, out = run(list_args)
            if code != 0 or out.strip():
                problems.append(f"left after cleanup: {' '.join(list_args[1:3])} for {project}")
    for key, target in (("home_fitch", home / "Fitch"), ("releases", home / "fitch-releases")):
        if own.owns(key) and target.exists():
            problems.append(f"left after cleanup: {target}")
    if own.owns("crontab") and run(["crontab", "-l"])[0] == 0:
        problems.append("left after cleanup: crontab")
    return problems


def _force_writable(function, path, _exc_info):
    os.chmod(path, 0o700)
    function(path)


# --------------------------------------------------------------------------- artifact security
ALLOWED_ARTIFACTS = re.compile(r"^(summary\.md|results\.json|performance\.json|diagnostics\.log|"
                               r"procedures/[0-9]{3}-[a-z0-9-]+\.(log|txt))$")
FORBIDDEN_PATTERNS = (
    ("bearer token", re.compile(r"(?i)bearer\s+(?!\*\*\*)[A-Za-z0-9._~+/-]{8,}")),
    ("JWT", re.compile(r"eyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{8,}")),
    ("credential-bearing URL", re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s:/@]+:(?!\*\*\*@)[^\s@/]+@")),
    ("password hash", re.compile(r"\$argon2(?:id|i|d)\$")),
    ("secret assignment", re.compile(r"(?:POSTGRES_PASSWORD|JWT_SECRET_KEY|FITCH_SMOKE_PASSWORD(?:_2)?)\s*[=:]\s*(?!\*\*\*)\S")),
)
MAX_ARTIFACT_BYTES = 20 * 1024 * 1024


def scan_artifacts(results, secrets_file):
    """Problems that make the results unsafe to upload (an empty list means safe).

    Checks the file allowlist, size, encoding, every generated secret value, and patterns for
    tokens, JWTs, credential-bearing URLs, password hashes and secret assignments. Reports only
    file names and the kind of finding, never the matched text."""
    results, problems = Path(results), []
    try:
        known = [s for s in json.loads(Path(secrets_file).read_text(encoding="utf-8")) if len(s) >= 6]
    except (OSError, ValueError):
        return ["the list of generated secrets is missing or unreadable: refusing to upload"]
    total = 0
    for path in sorted(p for p in results.rglob("*") if p.is_file() or p.is_symlink()):
        name = path.relative_to(results).as_posix()
        if path.is_symlink() or not ALLOWED_ARTIFACTS.match(name):
            problems.append(f"{name}: not an allowed artifact file")
            continue
        data = path.read_bytes()
        total += len(data)
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            problems.append(f"{name}: not UTF-8 text")
            continue
        if any(secret in text for secret in known):
            problems.append(f"{name}: contains a generated secret")
        for kind, pattern in FORBIDDEN_PATTERNS:
            if pattern.search(text):
                problems.append(f"{name}: contains a {kind}")
    if total > MAX_ARTIFACT_BYTES:
        problems.append(f"results are {total} bytes, over the {MAX_ARTIFACT_BYTES}-byte limit")
    return problems


def migration_revisions(files):
    """{revision: down_revision} from Alembic migration sources."""
    result = {}
    for text in files:
        rev = re.search(r"^revision(?:\s*:[^=\n]*)?\s*=\s*['\"]([^'\"]+)['\"]", text, re.M)
        down = re.search(r"^down_revision(?:\s*:[^=\n]*)?\s*=\s*(None|['\"]([^'\"]+)['\"])", text, re.M)
        if rev:
            result[rev.group(1)] = down.group(2) if down else None
    return result


def single_head(revisions):
    heads = sorted(set(revisions) - {d for d in revisions.values() if d})
    if len(heads) != 1:
        raise RehearsalFailure(f"expected exactly one Alembic head, found {heads}")
    return heads[0]


SEASON_MIGRATION = '''"""REHEARSAL ONLY (never committed): add clothing_items.season.

A compatible forward migration whose schema the previous release's models don't match.
"""
from alembic import op
import sqlalchemy as sa

revision = "rehearsal_n2_season"
down_revision = "{down}"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("clothing_items", sa.Column("season", sa.String(), nullable=False, server_default="ALL"))


def downgrade():
    op.drop_column("clothing_items", "season")
'''

BROKEN_MIGRATION = '''"""REHEARSAL ONLY (never committed): a migration that changes schema and data, then fails."""
from alembic import op
import sqlalchemy as sa

revision = "rehearsal_n2_broken"
down_revision = "{down}"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("clothing_items", sa.Column("rehearsal_broken", sa.String(), nullable=True))
    changed = op.get_bind().execute(sa.text("UPDATE clothing_items SET notes = 'REHEARSAL-BROKEN'")).rowcount
    print(f"rehearsal-broken: added column rehearsal_broken, updated {{changed}} rows", flush=True)
    raise RuntimeError("rehearsal: deliberate migration failure")


def downgrade():
    pass
'''


class Rehearsal:
    def __init__(self, args):
        self.args = args
        self.harness = Path(args.harness).resolve()
        self.results = Path(args.results).resolve()
        self.work = Path(args.work).resolve()
        self.workspace = Path(args.workspace).resolve()
        self.project = args.project
        self.home = Path.home()
        self.deploy = self.home / "Fitch"
        self.releases = self.home / "fitch-releases"
        self.readme = (self.harness / "README.md").read_text(encoding="utf-8")
        run_procedure.find_blocks(self.readme)  # the whole README must validate before anything runs
        self.secrets = []
        self.shell = {}  # variables the operator's shell would hold (RELEASE_DIR, RESTORE_FROM, RELEASE_COMMIT)
        self.steps = []
        self.negatives = []
        self.sequence = 0
        self.last_release_second = None
        self.env = dict(os.environ)
        self.env.update({"COMPOSE_PROJECT_NAME": self.project, "COMPOSE_PROGRESS": "plain",
                         "DOCKER_CLI_HINTS": "false", "GIT_TERMINAL_PROMPT": "0"})
        self.env.pop("BASE", None)
        self.sha = {}
        self.image_ids = {}
        self.rollback_tags = set()
        self.expected = None
        self.fixtures = None
        self.cron_original = None
        self.perf = None
        self.states = {}        # full database and volume states, by boundary (never uploaded)
        self.comparisons = []   # sanitized results of full-state comparisons
        self.restore_evidence = None
        self.runner = None
        (self.results / "procedures").mkdir(parents=True, exist_ok=True)
        self.ownership = Ownership(args.ownership, project=self.project, create=True)
        self.secrets_file = Path(args.secrets_file)

    def prepare_private_files(self):
        """The private work directory and the generated-secrets list: refuse to reuse existing ones."""
        for key, path in (("secrets_file", self.secrets_file), ("work", self.work)):
            self.check(not path.exists(), f"{path} already exists: refusing to reuse it")
            self.ownership.claim(key, path)
        with open(self.secrets_file, "x", encoding="utf-8") as handle:
            json.dump([], handle)
        os.chmod(self.secrets_file, 0o600)
        self.work.mkdir(parents=True)
        os.chmod(self.work, 0o700)

    def add_secret(self, *values):
        """Remember generated secrets: masked in every output, and checked for before upload."""
        self.secrets.extend(values)
        self.secrets_file.write_text(json.dumps(self.secrets), encoding="utf-8")

    # ------------------------------------------------------------------ utilities
    def note(self, text):
        print(self.sanitize(text), flush=True)

    def sanitize(self, text):
        return run_procedure.sanitize(text, self.secrets)

    def sh(self, args, cwd=None, check=True, timeout=900, env=None, input_text=None, stdin_path=None):
        cwd = cwd or (self.deploy if self.deploy.is_dir() else self.home)
        with open(stdin_path, "rb") if stdin_path else open(os.devnull, "rb") as stdin:
            completed = subprocess.run(args, cwd=str(cwd), env=env or self.env, capture_output=True, text=True,
                                       timeout=timeout, **({"input": input_text} if input_text is not None
                                                           else {"stdin": stdin}))
        if check and completed.returncode != 0:
            raise RehearsalFailure(f"command failed ({completed.returncode}): {' '.join(map(str, args[:6]))}...\n"
                                   + self.sanitize((completed.stdout + completed.stderr)[-3000:]))
        return completed

    def out(self, args, **kwargs):
        return self.sh(args, **kwargs).stdout.strip()

    @contextmanager
    def step(self, title):
        started = time.monotonic()
        self.note(f"\n=== {title}")
        try:
            yield
        except Exception as exc:
            self.steps.append((title, "FAILED", time.monotonic() - started, self.sanitize(str(exc))[:800]))
            raise
        self.steps.append((title, "passed", time.monotonic() - started, ""))

    def check(self, condition, message):
        if not condition:
            raise RehearsalFailure(message)

    def procedure(self, name, expect_failure=None, capture=(), state=None, cwd=None):
        """Run one README procedure. ``expect_failure`` is the text the failure output must contain."""
        self.sequence += 1
        env = dict(self.env)
        env.update(self.shell)
        result = run_procedure.run(name, self.readme, env, {"BASE_URL": BASE_URL, **self.shell, **(state or {})},
                                   capture=capture, secrets=self.secrets, cwd=str(cwd or self.deploy))
        label = f"{self.sequence:03d}-{name}"
        (self.results / "procedures" / f"{label}.log").write_text(
            f"procedure: {name}\nrelease_dir: {self.shell.get('RELEASE_DIR', '')}\nexit: {result.returncode}\n"
            f"seconds: {result.seconds:.1f}\nexpected: {'failure: ' + expect_failure if expect_failure else 'success'}\n"
            f"----\n{result.output}", encoding="utf-8")
        tail = result.output[-2500:]
        if expect_failure is None:
            if not result.ok:
                raise RehearsalFailure(f"procedure {name} failed (exit {result.returncode}):\n{tail}")
            self.shell.update(result.state)
        else:
            if result.ok:
                raise RehearsalFailure(f"procedure {name} was expected to fail ({expect_failure!r}) but succeeded")
            if expect_failure not in result.output:
                raise RehearsalFailure(f"procedure {name} failed for another reason than {expect_failure!r}:\n{tail}")
        self.note(f"procedure {name}: exit {result.returncode} ({result.seconds:.1f} s)")
        return result

    def readme_inline(self, command):
        """A one-line command the README gives in its text (not in a marked block), run in the operator's shell."""
        env = dict(self.env)
        env.update(self.shell)
        return self.sh(["bash", "-euo", "pipefail", "-c", command], env=env)

    # ------------------------------------------------------------------ deployment state
    def new_release_dir(self):
        while time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) == self.last_release_second:
            time.sleep(0.2)
        self.shell.pop("RESTORE_FROM", None)
        if not self.ownership.owns("releases"):
            self.check(not self.releases.exists(), "~/fitch-releases appeared since the preflight")
            self.ownership.claim("releases")
        result = self.procedure("procedures-setup", capture=("RELEASE_DIR",))
        release_dir = Path(self.shell["RELEASE_DIR"])
        self.last_release_second = release_dir.name
        self.check(release_dir.parent == self.releases and release_dir.is_dir(), f"unexpected RELEASE_DIR {release_dir}")
        self.check(not any(release_dir.iterdir()), f"{release_dir} isn't new")
        self.check(result.output.strip().endswith(str(release_dir)), "procedures-setup didn't print RELEASE_DIR")
        self.check(oct(release_dir.stat().st_mode & 0o777) == "0o700", "release directory isn't mode 700")
        return release_dir

    def deployment_env(self, release_dir=None):
        path = Path(release_dir or self.shell["RELEASE_DIR"]) / "deployment.env"
        values = {}
        for line in path.read_text(encoding="utf-8").splitlines():
            key, _, value = line.partition("=")
            values[key] = value  # last value wins, as with `source`
        return values

    def api_container(self, running_only=False):
        args = ["docker", "ps", "--quiet", "--no-trunc", "--filter", f"label=com.docker.compose.project={self.project}",
                "--filter", "label=com.docker.compose.service=api"]
        if not running_only:
            args.insert(2, "--all")
        return [c for c in self.out(args).splitlines() if c]

    def assert_api_stopped(self, context):
        running = self.api_container(running_only=True)
        self.check(not running, f"{context}: api containers are running: {running}")

    def assert_no_caddy(self, context):
        by_label = self.out(["docker", "ps", "--all", "--quiet", "--filter", f"label=com.docker.compose.project={self.project}",
                             "--filter", "label=com.docker.compose.service=caddy"])
        by_image = self.out(["docker", "ps", "--all", "--quiet", "--filter", "ancestor=caddy:2"])
        self.check(not by_label and not by_image, f"{context}: a Caddy container exists")

    def assert_api_running(self, expected_image, context):
        containers = self.api_container(running_only=True)
        self.check(len(containers) == 1, f"{context}: expected one running api container, found {len(containers)}")
        # `docker compose start` returns before the first health check (interval 30 s): wait for
        # Docker's own verdict, bounded, instead of trusting that the start command succeeded.
        deadline = time.monotonic() + 180
        while True:
            info = json.loads(self.out(["docker", "inspect", containers[0]]))[0]
            health = info["State"].get("Health", {}).get("Status")
            if health != "starting" or time.monotonic() > deadline:
                break
            time.sleep(2)
        self.check(info["State"]["Running"] and health == "healthy", f"{context}: api is not running healthy ({health})")
        self.check(info["Image"] == expected_image, f"{context}: api runs {info['Image']}, expected {expected_image}")
        labels = info["Config"]["Labels"]
        self.check(labels.get("com.docker.compose.config-hash") == self.config_hash(),
                   f"{context}: running api's config hash differs from the checkout's")
        mounts = {m["Destination"]: m.get("Name") for m in info["Mounts"]}
        self.check(mounts.get("/data/images") == f"{self.project}_image_data", f"{context}: wrong image volume {mounts}")
        self.note(f"{context}: api running, healthy, image {expected_image[:19]}, config hash matches")
        return containers[0]

    def config_hash(self):
        return self.out(["docker", "compose", "config", "--hash", "api"]).split()[-1]

    def image_of_service(self):
        return self.out(["docker", "image", "inspect", "--format", "{{ .Id }}", f"{self.project}-api"])

    def assert_identity(self, release_dir, expected_image=None, expected_revision=None):
        """P08: volumes, running image, configuration fingerprint as recorded by Identify."""
        d = self.deployment_env(release_dir)
        self.check(d["PROJECT"] == self.project, f"deployment.env PROJECT {d['PROJECT']}")
        self.check(d["IMAGE_VOLUME"] == f"{self.project}_image_data", f"IMAGE_VOLUME {d['IMAGE_VOLUME']}")
        self.check(d["DB_VOLUME"] == f"{self.project}_postgres_data", f"DB_VOLUME {d['DB_VOLUME']}")
        for volume in (d["IMAGE_VOLUME"], d["DB_VOLUME"]):
            owner = self.out(["docker", "volume", "inspect", "--format",
                              '{{ index .Labels "com.docker.compose.project" }}', volume])
            self.check(owner == self.project, f"volume {volume} belongs to {owner}")
        self.check(d["CONFIG_MATCHES_RUNNING"] == "yes", "CONFIG_MATCHES_RUNNING isn't yes")
        self.check(d["RUNNING_CONFIG_HASH"] == self.config_hash(), "recorded config hash differs from the checkout's")
        container = self.api_container()
        self.check(len(container) == 1, "expected exactly one api container")
        actual = self.out(["docker", "inspect", "--format", "{{ .Image }}", container[0]])
        self.check(d["RUNNING_IMAGE_ID"] == actual, "RUNNING_IMAGE_ID isn't the api container's image")
        if expected_image:
            self.check(actual == expected_image, f"running image {actual}, expected {expected_image}")
        if expected_revision:
            self.check(d["DB_REVISION"] == expected_revision, f"DB_REVISION {d['DB_REVISION']}, expected {expected_revision}")
        return d

    def db_revision(self):
        return self.runner.rows("SELECT version_num FROM alembic_version")[0]["version_num"]

    def column_exists(self, column):
        return bool(self.runner.rows(
            "SELECT column_name FROM information_schema.columns "
            f"WHERE table_name = 'clothing_items' AND column_name = '{column}'"))

    def counts(self):
        return self.runner.rows("SELECT (SELECT count(*) FROM users) AS users, "
                                "(SELECT count(*) FROM clothing_items) AS clothing_items, "
                                "(SELECT count(*) FROM outfits) AS outfits, (SELECT count(*) FROM outfit_items) AS outfit_items")[0]

    # ------------------------------------------------------------------ cron
    def crontab(self):
        completed = self.sh(["crontab", "-l"], check=False, cwd=self.home)
        return completed.stdout if completed.returncode == 0 else ""

    def assert_cron_paused(self, context):
        lines = self.crontab().splitlines()
        self.check(CRON_UNRELATED in lines, f"{context}: unrelated cron entry lost")
        self.check(not any("backend.image_cleanup" in line for line in lines), f"{context}: image cleanup not paused")
        self.note(f"{context}: image cleanup cron entry paused, unrelated entry kept")

    def assert_cron_restored(self, context):
        self.check(self.crontab() == self.cron_original, f"{context}: crontab differs from the original")
        self.note(f"{context}: crontab restored exactly")

    def restore_cron(self):
        # README: "restore the cron entries (`crontab "$RELEASE_DIR/crontab.before"`)"
        self.readme_inline('crontab "$RELEASE_DIR/crontab.before"')

    # ------------------------------------------------------------------ fixtures
    def snapshot(self, parts=("db", "images", "api")):
        reader = verify_fixtures.VolumeImageReader(f"{self.project}_image_data")
        return verify_fixtures.snapshot(self.fixtures, runner=self.runner, reader=reader, api=Api(BASE_URL), parts=parts)

    def assert_fixtures(self, context, parts=("db", "images", "api")):
        expected = {k: v for k, v in self.expected.items() if k in parts}
        diff = verify_fixtures.differences(expected, self.snapshot(parts))
        self.check(not diff, f"{context}: fixtures differ from the original snapshot:\n" + "\n".join(diff[:20]))
        db = self.expected["db"]
        self.note(f"{context}: fixtures identical ({', '.join(parts)}): {db['counts']}, revision {db['revision']}, "
                  f"{len(self.expected['images'])} image hashes")

    # ------------------------------------------------------------------ full database and volume state (F01)
    def full_state(self):
        reader = verify_fixtures.VolumeImageReader(f"{self.project}_image_data")
        return verify_fixtures.full_state(self.runner, reader)

    def capture_state(self, key):
        """Every row of every application table plus the whole image volume, at a boundary where
        nothing writes. Kept in memory on the runner only."""
        self.states[key] = self.full_state()
        description = verify_fixtures.describe(self.states[key])
        self.note(f"state '{key}': {description['rows']}, {description['files']} files, {description['fingerprint'][:16]}")
        return self.states[key]

    def assert_state(self, key, context):
        actual = self.full_state()
        diff = verify_fixtures.differences(self.states[key], actual, values=False)  # paths only: no values
        description = verify_fixtures.describe(actual)
        self.comparisons.append({"context": context, "expected": key, "identical": not diff,
                                 "differences": len(diff), **description})
        self.check(not diff, f"{context}: the full database/image state differs from '{key}':\n" + "\n".join(diff[:20]))
        self.note(f"{context}: full state identical to '{key}' ({description['rows']}, {description['files']} files)")

    # ------------------------------------------------------------------ health
    def health_and_smoke(self, context, expected_image):
        self.assert_api_running(expected_image, context)
        result = self.procedure("release-health")
        self.check("health: ok" in result.output and "HTTP/1.1 200" in result.output, f"{context}: health output")
        env = dict(self.env)
        env.update(self.smoke_env)
        smoke = self.sh([sys.executable, str(self.harness / "scripts" / "smoke_test.py"), "--base-url", BASE_URL],
                        env=env, check=False, cwd=self.work)
        text = self.sanitize(smoke.stdout + smoke.stderr)
        self.sequence += 1
        (self.results / "procedures" / f"{self.sequence:03d}-smoke-test.log").write_text(text, encoding="utf-8")
        self.check(smoke.returncode == 0 and "PASS" in text, f"{context}: smoke test failed:\n{text[-2000:]}")
        self.note(f"{context}: health ok, smoke test PASS")

    # ------------------------------------------------------------------ references and versions
    def resolve(self, ref, label):
        if not REF_PATTERN.match(ref or "") or ".." in ref:
            raise RehearsalFailure(f"{label}: invalid reference {ref!r}")
        for candidate in (f"refs/remotes/origin/{ref}", f"refs/tags/{ref}", ref):
            done = self.sh(["git", "rev-parse", "--verify", "--quiet", "--end-of-options", f"{candidate}^{{commit}}"],
                           cwd=self.workspace, check=False)
            if done.returncode == 0 and SHA_PATTERN.match(done.stdout.strip()):
                return done.stdout.strip()
        raise RehearsalFailure(f"{label}: {ref!r} isn't a commit in this repository")

    def git(self, *args, **kwargs):
        return self.out(["git", *args], **kwargs)

    def files_at(self, commit, directory, repo=None):
        repo = repo or self.deploy
        names = self.git("ls-tree", "--name-only", f"{commit}:{directory}", cwd=repo).splitlines()
        return {n: self.git("show", f"{commit}:{directory}/{n}", cwd=repo) for n in names if n.endswith(".py")}

    def head_at(self, commit, repo=None):
        return single_head(migration_revisions(self.files_at(commit, "alembic/versions", repo).values()))

    def synthetic_commit(self, base, message, files):
        """A commit on ``base`` with ``files`` replaced, made without touching the working tree or index."""
        env = dict(self.env)
        env.update(SYNTHETIC_IDENTITY)
        with tempfile.TemporaryDirectory(prefix="index-", dir=self.work) as tmp:
            env["GIT_INDEX_FILE"] = str(Path(tmp) / "index")
            self.sh(["git", "read-tree", base], env=env)
            for path, content in files.items():
                blob = self.sh(["git", "hash-object", "-w", "--stdin"], env=env, input_text=content).stdout.strip()
                self.sh(["git", "update-index", "--add", "--cacheinfo", f"100644,{blob},{path}"], env=env)
            tree = self.sh(["git", "write-tree"], env=env).stdout.strip()
            commit = self.sh(["git", "commit-tree", tree, "-p", base, "-m", message], env=env).stdout.strip()
        self.check(SHA_PATTERN.match(commit) is not None, "synthetic commit failed")
        return commit

    # ------------------------------------------------------------------ phases
    def preflight(self):
        with self.step("Preflight: disposable host, references, harness"):
            self.prepare_private_files()
            self.check(os.environ.get("REHEARSAL_DISPOSABLE_HOST") == "yes", "REHEARSAL_DISPOSABLE_HOST isn't yes")
            self.check(PROJECT_PATTERN.match(self.project) is not None, f"project {self.project}")
            self.check(not self.deploy.exists() and not self.releases.exists(), "~/Fitch or ~/fitch-releases already exists")
            for tool in ("docker", "git", "crontab", "pgrep", "curl", "sha256sum"):
                self.check(shutil.which(tool) is not None, f"{tool} is not installed")
            self.check(self.crontab() == "", "the runner user already has a crontab")
            label = f"label=com.docker.compose.project={self.project}"
            for kind in ("ps --all", "volume ls", "network ls"):
                found = self.out(["docker", *kind.split(), "--quiet", "--filter", label])
                self.check(not found, f"project {self.project} already has resources ({kind})")
            self.check(not self.out(["docker", "volume", "ls", "--quiet", "--filter", f"name=^{self.project}_"]),
                       f"volumes named {self.project}_* already exist")
            n, n1, head = self.validate_references()
            for sha, name in ((n, "baseline"), (n1, "release")):
                self.sh(["git", "update-ref", f"refs/rehearsal/{name}", sha], cwd=self.workspace)
            self.sha.update({"N": n, "N+1": n1})
            self.alembic_head = head
            self.ownership.claim("verified")  # disposable host, unique project, nothing pre-existing
            self.note(f"N (baseline) {n}\nN+1 (release) {n1}\nAlembic head of both: {head}")

    def validate_references(self):
        """Resolve N and N+1 to commits and reject selections this rehearsal can't run, before any
        deployment exists. Returns (N, N+1, the shared Alembic head)."""
        n = self.resolve(self.args.baseline_ref, "baseline_ref")
        n1 = self.resolve(self.args.release_ref, "release_ref")
        self.check(n != n1, "baseline and release are the same commit")
        self.check(self.args.harness_commit == n1, "the harness wasn't copied from the release commit (N+1)")
        descends = self.sh(["git", "merge-base", "--is-ancestor", n, n1], cwd=self.workspace, check=False)
        self.check(descends.returncode == 0, "the release doesn't descend from the baseline")
        phase1 = self.git("rev-parse", "--verify", f"{PHASE1_COMMIT}^{{commit}}", cwd=self.workspace)
        ok = self.sh(["git", "merge-base", "--is-ancestor", phase1, n], cwd=self.workspace, check=False)
        self.check(ok.returncode == 0, f"the baseline must contain #15 phase 1 ({PHASE1_COMMIT}): legacy fixtures need it")
        heads = (self.head_at(n, self.workspace), self.head_at(n1, self.workspace))
        self.check(heads[0] == heads[1], f"baseline and release have different Alembic heads ({heads[0]} -> {heads[1]}): "
                   "the ordinary N -> N+1 release scenario supports only releases without migrations")
        return n, n1, heads[0]

    def deploy_baseline(self):
        with self.step("Deploy N: clone, throwaway .env, build, migrate, start db and api (never Caddy)"):
            self.check(self.ownership.owns("verified") and not self.deploy.exists(), "~/Fitch isn't ours to create")
            self.ownership.claim("home_fitch")
            self.sh(["git", "clone", "--quiet", "--no-checkout", str(self.workspace), str(self.deploy)], cwd=self.home)
            self.git("fetch", "--quiet", "origin", "+refs/rehearsal/*:refs/rehearsal/*")
            self.git("checkout", "--quiet", "--detach", self.sha["N"])
            self.check(self.git("rev-parse", "HEAD") == self.sha["N"], "checkout isn't N")
            self.check(self.git("remote", "get-url", "origin") == str(self.workspace), "origin must be the local workspace")
            for commit in (self.sha["N"], self.sha["N+1"]):
                self.check(self.git("cat-file", "-t", commit) == "commit", f"{commit} missing in the checkout")
            pg_password, jwt_secret = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
            self.add_secret(pg_password, jwt_secret)
            env_file = self.deploy / ".env"
            env_file.write_text(f"POSTGRES_PASSWORD={pg_password}\nJWT_SECRET_KEY={jwt_secret}\n", encoding="utf-8")
            os.chmod(env_file, 0o600)
            self.check(self.git("status", "--porcelain") == "", "the checkout isn't clean (.env must be ignored)")
            self.sh(["docker", "compose", "config", "--quiet"])
            self.ownership.claim("image_tags", f"{self.project}-api")
            self.sh(["docker", "compose", "build", "api"], timeout=1800)
            self.image_ids["N"] = self.image_of_service()
            self.ownership.claim("image_ids", self.image_ids["N"])
            self.sh(["docker", "compose", "run", "--rm", "api", "alembic", "upgrade", "head"])
            current = self.out(["docker", "compose", "run", "--rm", "--no-deps", "api", "alembic", "current"])
            self.check(current.endswith("(head)"), f"alembic current: {current}")
            self.sh(["docker", "compose", "up", "-d", "--wait", "--wait-timeout", "180", "db", "api"])
            self.runner = verify_fixtures.PsqlRunner(self.deploy, self.env)
            self.assert_api_running(self.image_ids["N"], "N deployed")
            self.assert_no_caddy("N deployed")

        with self.step("Persistent fixtures, smoke accounts and test cron entries"):
            self.fixtures = seed_fixtures.seed(Api(BASE_URL), self.runner)
            self.add_secret(*[u["password"] for u in self.fixtures["users"]])
            self.smoke_env = {"FITCH_SMOKE_EMAIL": f"smoke-a-{secrets.token_hex(4)}@example.com",
                              "FITCH_SMOKE_PASSWORD": "Sm-" + secrets.token_urlsafe(18),
                              "FITCH_SMOKE_EMAIL_2": f"smoke-b-{secrets.token_hex(4)}@example.com",
                              "FITCH_SMOKE_PASSWORD_2": "Sm-" + secrets.token_urlsafe(18)}
            self.add_secret(self.smoke_env["FITCH_SMOKE_PASSWORD"], self.smoke_env["FITCH_SMOKE_PASSWORD_2"])
            env = dict(self.env)
            env.update(self.smoke_env)
            self.sh([sys.executable, str(self.harness / "scripts" / "smoke_test.py"), "--register", "--base-url", BASE_URL],
                    env=env, cwd=self.work)
            self.expected = self.snapshot()
            db = self.expected["db"]
            nulls = [i for i in db["items"] if i["status"] is None or i["pattern"] is None]
            self.check(len(nulls) == 2 and db["counts"]["users"] == 2 and db["counts"]["outfits"] == 3
                       and len(self.expected["images"]) == 6, f"unexpected fixture snapshot: {db['counts']}")
            legacy = next(i for i in self.expected["api"][self.fixtures["users"][0]["email"]]["items"]
                          if i["id"] == self.fixtures["item_ids"]["legacy_top"])
            self.check(legacy["status"] is None and legacy["created_at"] is None, "legacy NULLs not returned as null")
            self.cron_original = f"# fitch rehearsal test crontab\n{CRON_UNRELATED}\n{CRON_CLEANUP}\n"
            self.check(self.crontab() == "", "a crontab appeared since the preflight")
            self.ownership.claim("crontab")
            self.sh(["crontab", "-"], input_text=self.cron_original, cwd=self.home)
            self.check(self.crontab() == self.cron_original, "crontab not installed")
            (self.work / "fixtures.json").write_text(json.dumps(self.fixtures), encoding="utf-8")
            self.note(f"fixtures: {db['counts']}, {len(self.expected['images'])} images, revision {db['revision']}")

    def persistence(self):
        lifecycle = [
            ("container restart (db, api)", [["docker", "compose", "restart", "db", "api"]]),
            ("container removal without volume deletion (api, db)", [
                ["docker", "compose", "stop", "api", "db"], ["docker", "compose", "rm", "--force", "api", "db"]]),
            ("container recreation (db, api)", [
                ["docker", "compose", "up", "-d", "--force-recreate", "--no-build", "--wait", "--wait-timeout", "180", "db", "api"]]),
        ]
        self.capture_state("before persistence tests")  # nothing writes during these tests
        for title, commands in lifecycle:
            with self.step(f"Persistence: {title}"):
                before = self.api_container()
                for command in commands:
                    self.sh(command)
                if "removal" in title:
                    self.check(not self.api_container(), "api container still exists after removal")
                    volumes = self.out(["docker", "volume", "ls", "--quiet", "--filter",
                                        f"label=com.docker.compose.project={self.project}"]).split()
                    self.check({f"{self.project}_image_data", f"{self.project}_postgres_data"} <= set(volumes),
                               f"volumes removed: {volumes}")
                self.sh(["docker", "compose", "up", "-d", "--no-build", "--wait", "--wait-timeout", "180", "db", "api"])
                after = self.api_container()
                if "restart" in title:
                    self.check(after == before, "restart must keep the same container")
                else:
                    self.check(after != before, "the api container wasn't replaced")
                self.assert_api_running(self.image_ids["N"], title)
                self.assert_state("before persistence tests", f"after {title}")
                self.assert_fixtures(title)
                self.assert_no_caddy(title)

    def release(self, key, commit, migrates=True):
        """README release steps 2-7 for ``commit``. Returns the release directory."""
        release_dir = self.new_release_dir()
        previous = self.image_of_service() if key == "N+1" else None
        self.procedure("identify")
        before = self.assert_identity(release_dir)
        tag = f"fitch-api-rollback:{release_dir.name}"  # the tag the README block creates
        self.check(self.sh(["docker", "image", "inspect", tag], check=False).returncode != 0, f"{tag} already exists")
        self.ownership.claim("image_tags", tag)
        self.procedure("release-keep-image")
        d = self.deployment_env(release_dir)
        self.check(d["ROLLBACK_IMAGE"] == tag, f"unexpected rollback tag {d['ROLLBACK_IMAGE']}")
        self.rollback_tags.add(d["ROLLBACK_IMAGE"])
        self.check(self.out(["docker", "image", "inspect", "--format", "{{ .Id }}", d["ROLLBACK_IMAGE"]])
                   == before["RUNNING_IMAGE_ID"], "rollback tag doesn't point at the running image")
        self.procedure("release-build", capture=("RELEASE_COMMIT",), state={"RELEASE_COMMIT": commit})
        self.check(self.shell["RELEASE_COMMIT"] == commit, "RELEASE_COMMIT not kept in the shell")
        d = self.deployment_env(release_dir)
        self.check(self.git("rev-parse", "HEAD") == commit and d["RELEASE_COMMIT"] == commit, "release identity")
        self.check(d["NEW_IMAGE_ID"] == self.image_of_service(), "NEW_IMAGE_ID isn't the built service image")
        self.check((release_dir / "running-config" / "compose.yaml").is_file()
                   and (release_dir / "release-config" / "compose.yaml").is_file(), "running/release config not kept")
        self.image_ids[key] = d["NEW_IMAGE_ID"]
        self.ownership.claim("image_ids", d["NEW_IMAGE_ID"])
        if previous:
            self.note(f"N+1 image {'identical to' if previous == d['NEW_IMAGE_ID'] else 'differs from'} N image")
        self.stop_writers("release " + key)
        self.backup(release_dir)
        return release_dir

    def stop_writers(self, context):
        self.procedure("stop-writers-pause")
        self.assert_cron_paused(context)
        self.check(Path(self.shell["RELEASE_DIR"], "crontab.before").read_text(encoding="utf-8")
                   in (self.cron_original, self.paused_cron()), f"{context}: crontab.before isn't a known crontab")
        result = self.procedure("stop-writers-check")
        self.check("all writers stopped" in result.output, f"{context}: writers check output")
        self.assert_api_stopped(context)
        self.assert_no_caddy(context)

    def paused_cron(self):
        return "".join(line + "\n" for line in self.cron_original.splitlines() if "backend.image_cleanup" not in line)

    def backup(self, release_dir):
        self.assert_api_stopped("before backup")
        self.procedure("coordinated-backup")
        result = self.procedure("verify-backup")
        self.check("backup verified:" in result.output, "verify-backup output")
        # Writers are stopped: the live state is exactly what the backup set holds.
        self.capture_state(f"backup {release_dir.name}")
        manifest = (release_dir / "backup" / "MANIFEST").read_text(encoding="utf-8")
        d = self.deployment_env(release_dir)
        for key, value in (("project", self.project), ("image_volume", d["IMAGE_VOLUME"]), ("db_volume", d["DB_VOLUME"]),
                           ("running_image_id", d["RUNNING_IMAGE_ID"]), ("db_revision", d["DB_REVISION"]),
                           ("config_matches_running", "yes")):
            self.check(f"{key}={value}" in manifest.splitlines(), f"MANIFEST {key} isn't {value}")
        counts = self.counts()
        for table, count in counts.items():
            self.check(f"count_{table}={count}" in manifest.splitlines(), f"MANIFEST count_{table}")
        names = sorted(p.name for p in (release_dir / "backup").iterdir())
        for name in ("Caddyfile", "MANIFEST", "SHA256SUMS", "compose.yaml", "db.dump", "env", "images.tar.gz"):
            self.check(name in names, f"backup lacks {name}")
            self.check(oct((release_dir / "backup" / name).stat().st_mode & 0o777) == "0o600", f"{name} isn't mode 600")
        self.sequence += 1
        (self.results / "procedures" / f"{self.sequence:03d}-backup-manifest.txt").write_text(
            f"{release_dir.name}/backup\n{manifest}\nfiles: {', '.join(names)}\n", encoding="utf-8")

    def normal_release(self):
        with self.step("Normal release N -> N+1 (README steps 1-10)"):
            release_dir = self.release("N+1", self.sha["N+1"])
            self.procedure("offsite-copy", state={"RELEASE_NAME": release_dir.name}, cwd=self.work)
            copy = self.work / f"fitch-backup-{release_dir.name}"
            self.check((copy / "db.dump").is_file(), "off-Droplet copy missing")
            shutil.rmtree(copy)
            self.procedure("release-migrate")
            self.procedure("release-verify-db")
            self.check(self.db_revision() == self.expected["db"]["revision"][0], "revision changed by a no-migration release")
            self.procedure("release-start")
            self.health_and_smoke("N+1 started", self.image_ids["N+1"])
            self.procedure("release-end-maintenance")
            self.assert_cron_restored("N+1 end maintenance")
            log = (self.releases / "deployments.log").read_text(encoding="utf-8").splitlines()
            self.check(log and f"commit={self.sha['N+1']}" in log[-1] and f"image={self.image_ids['N+1']}" in log[-1],
                       "deployments.log entry")
            self.assert_fixtures("after the N+1 release")
            self.assert_no_caddy("after the N+1 release")

        with self.step("End-to-end API checks on N+1"):
            lines = []
            code = e2e_check.main(["--base-url", BASE_URL], out=lines.append)
            self.sequence += 1
            (self.results / "procedures" / f"{self.sequence:03d}-e2e-check.log").write_text(
                self.sanitize("\n".join(lines)), encoding="utf-8")
            self.check(code == 0, "end-to-end checks failed:\n" + self.sanitize("\n".join(lines[-15:])))
            self.note(lines[-1])

        with self.step("docs/api.md walkthrough on N+1 (no substitutions)"):
            text = (self.harness / "docs" / "api.md").read_text(encoding="utf-8")
            match = re.search(r"```bash\n(# walkthrough\n.*?)```", text, re.S)
            self.check(match is not None, "walkthrough block not found in docs/api.md")
            self.check(not run_procedure.PLACEHOLDER.findall(match.group(1)), "walkthrough has placeholders")
            with tempfile.TemporaryDirectory(prefix="walkthrough-", dir=self.work) as tmp:
                script = Path(tmp, "walkthrough.sh")
                script.write_text(match.group(1), encoding="utf-8", newline="\n")
                done = self.sh(["bash", str(script)], cwd=tmp, check=False)
            output = self.sanitize(done.stdout + done.stderr)
            self.sequence += 1
            (self.results / "procedures" / f"{self.sequence:03d}-api-walkthrough.log").write_text(output, encoding="utf-8")
            self.check(done.returncode == 0, f"walkthrough failed:\n{output[-2000:]}")
            for expected in ("image: 200 image/jpeg", "image without token: 401", "delete outfit: 204", "Renamed look"):
                self.check(expected in output, f"walkthrough output lacks {expected!r}")
            self.check(output.count(": 204") == 4, "walkthrough deletions")
            self.assert_fixtures("after end-to-end checks")

    def schema_release(self):
        with self.step("Schema-changing release N+1 -> N+2 (synthetic migration)"):
            base = self.sha["N+1"]
            head = self.head_at(base)
            models = self.git("show", f"{base}:backend/models.py") + "\n"
            self.check(models.count(MODEL_ANCHOR) == 1, "models.py anchor for the synthetic column not found")
            n2 = self.synthetic_commit(base, "rehearsal: add clothing_items.season (synthetic, never pushed)", {
                "alembic/versions/29991231_9998_rehearsal_season.py": SEASON_MIGRATION.format(down=head),
                "backend/models.py": models.replace(
                    MODEL_ANCHOR, MODEL_ANCHOR + '    season = Column(String, nullable=False, server_default="ALL")\n'),
            })
            self.sha["N+2"] = n2
            self.r2 = self.release("N+2", n2)
            self.procedure("release-migrate")
            self.procedure("release-verify-db")
            self.check(self.db_revision() == "rehearsal_n2_season" and self.column_exists("season"), "N+2 schema")
            self.procedure("release-start")
            self.health_and_smoke("N+2 started", self.image_ids["N+2"])
            self.note("N+2 acceptance treated as failed: stopping the API (README: Step 8 or 9 failed)")
            self.sh(["docker", "compose", "stop", "api"])
            self.assert_api_stopped("N+2 stopped")

        with self.step("Negative D: rollback without restore is refused on the migrated schema"):
            self.capture_state("N+2 stopped")
            result = self.procedure("rollback", expect_failure="the previous version expects")
            self.check("restore first" in result.output, "rollback refusal reason")
            self.assert_api_stopped("after refused rollback")
            self.assert_state("N+2 stopped", "after the refused rollback (negative D)")
            self.check(self.db_revision() == "rehearsal_n2_season" and self.column_exists("season"), "schema changed")
            self.negatives.append(("D", "incompatible application and schema",
                                   "rollback refused: 'database is at rehearsal_n2_season, the previous version expects "
                                   f"{self.expected['db']['revision'][0]}: restore first'; API stayed stopped"))

        with self.step("Failed-release recovery: restore steps 1-5 (new release dir), then roll back"):
            self.new_release_dir()
            self.procedure("identify")
            self.stop_writers("recovery")
            self.procedure("restore-prepare", capture=("RESTORE_FROM",), state={"RESTORE_RELEASE_NAME": self.r2.name})
            self.check(self.shell["RESTORE_FROM"] == str(self.r2 / "backup"), "RESTORE_FROM")
            self.backup(Path(self.shell["RELEASE_DIR"]))   # step 2: recovery point
            self.restore_data()
            self.shell["RELEASE_DIR"] = str(self.r2)          # README: switch back to the failed release directory
            self.shell.pop("RESTORE_FROM", None)
            self.assert_api_stopped("before rollback")
            self.procedure("rollback")
            self.check(self.git("rev-parse", "HEAD") == self.sha["N+1"], "rollback checkout isn't N+1")
            self.check(not self.column_exists("season"), "season column survived the restore")
            self.health_and_smoke("rolled back to N+1", self.image_ids["N+1"])
            self.restore_cron()
            self.assert_cron_restored("after rollback")
            self.assert_fixtures("after restore and rollback")

    def restore_data(self):
        result = self.procedure("restore-db")
        self.check("database restored at revision" in result.output, "restore-db output")
        stage = f"{self.project}_image_restore_{Path(self.shell['RELEASE_DIR']).name}"  # named by the README block
        self.check(self.sh(["docker", "volume", "inspect", stage], check=False).returncode != 0, f"{stage} already exists")
        self.ownership.claim("staging_volumes", stage)
        result = self.procedure("restore-stage-images")
        self.check("staged:" in result.output, "restore-stage-images output")
        result = self.procedure("restore-replace-images")
        self.check("images restored:" in result.output, "restore-replace-images output")
        stage = self.deployment_env()["STAGE"]
        self.check(self.sh(["docker", "volume", "inspect", stage], check=False).returncode != 0, "staging volume left")
        source = Path(self.shell["RESTORE_FROM"]).parent.name
        self.assert_state(f"backup {source}", f"restored from {source} (restore steps 3-5)")
        self.assert_fixtures("restored data", parts=("db", "images"))

    def broken_release(self):
        with self.step("Negative E: failing migration N+1 -> N+2-broken, rollback without restore"):
            base = self.sha["N+1"]
            broken = self.synthetic_commit(base, "rehearsal: failing migration (synthetic, never pushed)", {
                "alembic/versions/29991231_9999_rehearsal_broken.py": BROKEN_MIGRATION.format(down=self.head_at(base)),
            })
            self.sha["N+2-broken"] = broken
            items_before = self.counts()["clothing_items"]
            self.check(items_before > 0, "no rows for the broken migration to modify")
            release_dir = self.release("N+2-broken", broken)
            self.procedure("release-migrate", expect_failure="rehearsal: deliberate migration failure")
            log = (release_dir / "migrate.log").read_text(encoding="utf-8")
            self.check(f"updated {items_before} rows" in log and "rehearsal_broken" in log,
                       "the broken migration didn't modify schema and data before failing")
            self.assert_api_stopped("after the failed migration")
            revision = self.deployment_env(release_dir)["DB_REVISION"]
            self.check(self.db_revision() == revision, "revision changed by the failed migration")
            self.check(not self.column_exists("rehearsal_broken"), "synthetic column wasn't rolled back")
            changed = self.runner.rows("SELECT count(*) AS n FROM clothing_items WHERE notes = 'REHEARSAL-BROKEN'")[0]["n"]
            self.check(changed == 0, "synthetic data change wasn't rolled back")
            sizes = self.procedure("failed-migration-table-sizes")
            self.check("table sizes unchanged" in sizes.output, "table sizes")
            self.assert_state(f"backup {release_dir.name}", "after the failed migration (negative E)")
            self.assert_fixtures("after the failed migration", parts=("db", "images"))
            self.procedure("rollback")
            self.health_and_smoke("rolled back after the failed migration", self.image_ids["N+1"])
            self.restore_cron()
            self.assert_cron_restored("after the failed-migration rollback")
            self.assert_fixtures("after the failed-migration rollback")
            self.negatives.append(("E", "failed migration", "failed with 'rehearsal: deliberate migration failure' after "
                                   f"adding a column and updating {items_before} rows; revision, schema, data, counts and "
                                   "images unchanged; rollback without restore started N+1"))

    def standalone(self):
        with self.step("Standalone backup, resume, fixture changes"):
            backup_dir = self.new_release_dir()
            self.procedure("identify")
            self.assert_identity(backup_dir, expected_image=self.image_ids["N+1"])
            self.stop_writers("standalone backup")
            self.backup(backup_dir)
            self.procedure("backup-resume")
            self.health_and_smoke("resumed after backup", self.image_ids["N+1"])
            self.assert_cron_restored("after standalone backup")
            self.r5 = backup_dir
            self.modify_fixtures()
            changed = self.snapshot()
            found = {}
            for part in ("db", "images", "api"):  # each part on its own: differences() stops at 50 entries
                found[part] = verify_fixtures.differences({part: self.expected[part]}, {part: changed[part]})
                self.check(found[part], f"fixture change not detected in /{part}")
            self.note("fixture changes detected: " + ", ".join(f"{p} {len(d)}" for p, d in found.items()))

        with self.step("Standalone restore steps 1-7"):
            self.new_release_dir()
            self.procedure("identify")
            self.stop_writers("standalone restore")
            self.procedure("restore-prepare", capture=("RESTORE_FROM",), state={"RESTORE_RELEASE_NAME": self.r5.name})
            self.backup(Path(self.shell["RELEASE_DIR"]))
            self.restore_data()
            result = self.procedure("restore-check-standalone")
            self.check(f"restored data is compatible with {self.image_ids['N+1']}" in result.output, "compatibility")
            self.procedure("restore-start")
            self.health_and_smoke("standalone restore", self.image_ids["N+1"])
            self.restore_cron()
            self.assert_cron_restored("after standalone restore")
            self.assert_fixtures("after standalone restore")

    def modify_fixtures(self):
        api = Api(BASE_URL)
        user = self.fixtures["users"][0]
        token = expect_status(api.request("POST", "/auth/login", json_body={"email": user["email"], "password": user["password"]}),
                              200, "fixture login").json()["access_token"]
        ids = self.fixtures["item_ids"]
        steps = [
            api.request("DELETE", f"/items/{ids['tee']}", token=token).status == 204,
            api.request("PATCH", f"/outfits/{self.fixtures['outfit_ids']['casual']}", token=token,
                        json_body={"outfit_name": "Changed after backup"}).status == 200,
            api.request("POST", f"/items/{ids['jeans']}/dirty", token=token).status == 200,
            api.request("POST", f"/items/{ids['jacket']}/image", token=token,
                        files={"file": ("new.png", seed_fixtures.png((1, 2, 3)), "image/png")}).status == 200,
        ]
        created = api.request("POST", "/items", token=token, json_body={"name": "Added after backup", "category": "TOP",
                                                                        "primary_color": "pink"})
        self.check(all(steps) and created.status == 201, "fixture modifications failed")

    def negative_a(self):
        with self.step("Negative A: checksum mismatch rejected by restore step 1"):
            copy = self.disposable_copy("negative-a")
            with open(copy / "backup" / "images.tar.gz", "ab") as handle:
                handle.write(b"tampered")
            self.new_release_dir()
            self.procedure("identify")
            self.stop_writers("negative A")
            self.capture_state("negative A, writers stopped")
            result = self.procedure("restore-prepare", expect_failure="images.tar.gz: FAILED",
                                    state={"RESTORE_RELEASE_NAME": copy.name})
            self.check("did NOT match" in result.output, "sha256sum mismatch message")
            self.assert_api_stopped("negative A")
            self.assert_state("negative A, writers stopped", "after the rejected restore (negative A)")
            self.assert_fixtures("negative A", parts=("db", "images"))
            self.resume_after_negative("negative A")
            self.negatives.append(("A", "checksum mismatch", "restore step 1 stopped at 'images.tar.gz: FAILED' "
                                   "before any restoration; database and images unchanged"))

    def negative_b(self):
        with self.step("Negative B: corrupted database archive fails restore step 3 atomically"):
            copy = self.disposable_copy("negative-b")
            dump = copy / "backup" / "db.dump"
            data = dump.read_bytes()
            # Cut the end of the last table-data block. The table of contents at the start stays
            # readable (checked below), so pg_restore starts restoring, inside its transaction,
            # before it hits the damage.
            dump.write_bytes(data[:-64])
            listed = self.sh(["docker", "compose", "exec", "-T", "db", "pg_restore", "--list"], check=False,
                             input_text=None, stdin_path=dump)
            self.check(listed.returncode == 0, "the corrupted dump's table of contents must stay readable")
            sums = "".join(f"{hashlib.sha256((copy / 'backup' / n).read_bytes()).hexdigest()}  {n}\n"
                           for n in ("db.dump", "images.tar.gz", "env", "compose.yaml", "Caddyfile", "MANIFEST"))
            (copy / "backup" / "SHA256SUMS").write_text(sums, encoding="utf-8")  # deliberately updated test manifest
            self.new_release_dir()
            self.procedure("identify")
            self.stop_writers("negative B")
            self.procedure("restore-prepare", capture=("RESTORE_FROM",), state={"RESTORE_RELEASE_NAME": copy.name})
            self.backup(Path(self.shell["RELEASE_DIR"]))
            before = f"backup {Path(self.shell['RELEASE_DIR']).name}"
            revision = self.db_revision()
            table_data = sum(" TABLE DATA " in line for line in listed.stdout.splitlines())
            # Evidence that restoration really began (rehearsal-only, disposable database): PostgreSQL
            # logs every DDL and COPY statement of new sessions of the fitch role while restore-db runs.
            self.runner.execute("ALTER ROLE fitch SET log_statement = 'mod'")
            since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 1))  # RFC 3339, as docker logs expects
            result = self.procedure("restore-db", expect_failure="pg_restore: error")
            self.runner.execute("ALTER ROLE fitch RESET log_statement")
            leftover = self.runner.rows("SELECT s.setconfig::text AS c FROM pg_db_role_setting s "
                                        "JOIN pg_roles r ON r.oid = s.setrole WHERE r.rolname = 'fitch'")
            self.check(not any("log_statement" in (row["c"] or "") for row in leftover), "log_statement wasn't reset")
            logs = self.out(["docker", "compose", "logs", "--no-color", "--since", since, "db"])
            statements = [s.strip() for s in re.findall(r"LOG:\s+statement:\s*(.*)", logs)]
            restore = [s for s in statements if not s.upper().startswith(("ALTER ROLE", "SELECT"))]
            kinds = {
                "drop": sum(s.startswith("DROP ") or " DROP CONSTRAINT " in s for s in restore),
                "create_table": sum(s.startswith("CREATE TABLE ") for s in restore),
                "copy": sum(s.startswith("COPY ") for s in restore),
                "post_data": sum(s.startswith("CREATE INDEX ") or s.startswith("CREATE UNIQUE INDEX ")
                                 or " ADD CONSTRAINT " in s for s in restore),
            }
            errors = re.findall(r"pg_restore: error: [^\r\n]*", result.output)
            self.check(errors and any("end of file" in e or "could not uncompress" in e for e in errors),
                       f"restore-db failed, but not because of the truncated archive: {errors}")
            self.check(kinds["drop"] > 0 and kinds["create_table"] > 0 and kinds["copy"] > 0,
                       f"no evidence that restoration started before the failure: {kinds}")
            self.check(kinds["post_data"] == 0, f"post-data statements ran, so the failure wasn't mid-restore: {kinds}")
            self.check("database restored at revision" not in result.output, "restore-db reported success")
            self.check(self.db_revision() == revision, "revision changed")
            self.assert_api_stopped("negative B")
            self.assert_state(before, "after the failed restore (negative B)")
            self.assert_fixtures("negative B", parts=("db", "images"))
            self.restore_evidence = {"table_data_entries_in_archive": table_data, "statements_executed": kinds,
                                     "pg_restore_errors": errors[:3]}
            self.note(f"negative B evidence: {self.restore_evidence}")
            self.resume_after_negative("negative B")
            self.negatives.append(("B", "corrupted database archive", f"checksums and `pg_restore --list` passed; "
                                   f"restore step 3 ran {kinds['drop']} DROP, {kinds['create_table']} CREATE TABLE and "
                                   f"{kinds['copy']} COPY statements (of {table_data} table-data entries), then failed "
                                   f"with '{errors[0]}' before any post-data step; the single transaction rolled back: "
                                   "full database and image state identical, API offline"))

    def negative_c(self):
        with self.step("Negative C: missing referenced image rejected by backup verification"):
            api = Api(BASE_URL)
            email, password = f"neg-c-{secrets.token_hex(4)}@example.com", "Nc-" + secrets.token_urlsafe(18)
            self.add_secret(password)
            expect_status(api.request("POST", "/auth/register", json_body={
                "email": email, "display_name": "Neg C", "password": password}), 201, "negative C register")
            token = expect_status(api.request("POST", "/auth/login", json_body={"email": email, "password": password}),
                                  200, "negative C login").json()["access_token"]
            item = expect_status(api.request("POST", "/items", token=token, json_body={
                "name": "Neg C", "category": "TOP", "primary_color": "red"}), 201, "negative C item").json()["id"]
            self.check(api.request("POST", f"/items/{item}/image", token=token,
                                   files={"file": ("c.png", seed_fixtures.png((9, 9, 9)), "image/png")}).status == 200,
                       "negative C upload")
            key = self.runner.rows(f"SELECT image_key FROM clothing_items WHERE id = {int(item)}")[0]["image_key"]
            self.check(IMAGE_KEY_PATTERN.match(key or "") is not None, f"unexpected image key {key!r}")
            self.sh(["docker", "run", "--rm", "-v", f"{self.project}_image_data:/data", "--entrypoint", "rm", "postgres:16",
                     "--", f"/data/{key}"])
            self.new_release_dir()
            self.procedure("identify")
            self.stop_writers("negative C")
            self.capture_state("negative C, writers stopped")
            self.procedure("coordinated-backup")
            self.procedure("verify-backup", expect_failure="1 referenced image(s) are missing from the archive")
            self.assert_api_stopped("negative C")
            self.assert_state("negative C, writers stopped", "after the rejected backup (negative C)")
            self.assert_fixtures("negative C", parts=("db", "images"))
            self.resume_after_negative("negative C")
            self.check(api.request("DELETE", f"/items/{item}", token=token).status == 204, "negative C cleanup")
            cleanup = self.sh(["docker", "compose", "run", "--rm", "--no-deps", "api", "python", "-m",
                               "backend.image_cleanup"], check=False)
            self.check(cleanup.returncode == 0, "image references and files out of sync after negative C:\n"
                       + self.sanitize(cleanup.stdout + cleanup.stderr)[-1500:])
            self.assert_fixtures("after negative C")
            self.negatives.append(("C", "missing referenced image", "verify-backup stopped with '1 referenced image(s) "
                                   "are missing from the archive'; fixtures unchanged"))

    def disposable_copy(self, suffix):
        copy = self.releases / f"{self.r5.name}-{suffix}"
        shutil.copytree(self.r5 / "backup", copy / "backup")
        os.chmod(copy, 0o700)
        return copy

    def resume_after_negative(self, context):
        # Data was verified unchanged above; resume the way a standalone backup resumes.
        self.procedure("backup-resume")
        self.health_and_smoke(f"resumed after {context}", self.image_ids["N+1"])
        self.assert_cron_restored(f"after {context}")

    def performance(self):
        with self.step("Performance benchmark (1 CPU, 2 GiB API container)"):
            container = self.api_container(running_only=True)[0]
            self.sh(["docker", "update", "--cpus", "1", "--memory", "2g", "--memory-swap", "2g", container])
            host = json.loads(self.out(["docker", "inspect", "--format", "{{ json .HostConfig }}", container]))
            self.check(host["NanoCpus"] == 1_000_000_000 and host["Memory"] == 2 * 1024**3
                       and host["MemorySwap"] == 2 * 1024**3, f"limits not applied: {host['NanoCpus']} {host['Memory']}")
            output = self.results / "performance.json"
            lines = []
            code = perf_benchmark.main(["--base-url", BASE_URL, "--container", container, "--output", str(output)],
                                       out=lines.append)
            self.perf = json.loads(output.read_text(encoding="utf-8"))
            self.perf["limits"] = {"nano_cpus": host["NanoCpus"], "memory_bytes": host["Memory"],
                                   "memory_swap_bytes": host["MemorySwap"]}
            output.write_text(json.dumps(self.perf, indent=1), encoding="utf-8")
            self.check(code == 0, "benchmark failures:\n" + "\n".join(lines[-10:]))
            self.assert_fixtures("after the benchmark")
            self.assert_no_caddy("final")

    def diagnostics(self):
        """Sanitized container state and recent logs for a failed run (never configuration or .env)."""
        if not (self.ownership.owns("home_fitch") and self.deploy.is_dir()):
            return  # never run commands in a ~/Fitch this run didn't create
        parts = []
        for title, args in (("containers", ["docker", "compose", "ps", "--all"]),
                            ("api log", ["docker", "compose", "logs", "--no-color", "--tail", "150", "api"]),
                            ("db log", ["docker", "compose", "logs", "--no-color", "--tail", "80", "db"]),
                            ("checkout", ["git", "log", "-1", "--format=%H %s"])):
            try:
                done = self.sh(args, check=False, timeout=120)
                parts.append(f"## {title}\n{done.stdout}{done.stderr}")
            except Exception as exc:  # noqa: BLE001 - diagnostics are best effort and say so
                parts.append(f"## {title}\nunavailable: {type(exc).__name__}")
        text = run_procedure.sanitize("\n".join(parts), self.secrets)
        text = re.sub(r"(?i)(password|secret|token)(\S*\s*[=:]\s*)\S+", r"\1\2***", text)
        (self.results / "diagnostics.log").write_text(text, encoding="utf-8")

    # ------------------------------------------------------------------ report
    def write_summary(self, error):
        lines = ["# Release rehearsal (disposable GitHub runner)", "",
                 f"**Result: {'FAILED' if error else 'PASSED'}**", "",
                 "Disposable Docker host only: no production connection, credentials, deployment or Caddy.", "",
                 "## Versions", "", "| Version | Commit |", "| --- | --- |"]
        lines += [f"| {k} | `{v}` |" for k, v in self.sha.items()]
        lines += ["", "N+2 and N+2-broken are synthetic commits created on the runner, never pushed.", "",
                  "## Steps", "", "| Step | Result | Seconds |", "| --- | --- | --- |"]
        lines += [f"| {t} | {r} | {s:.0f} |" for t, r, s, _ in self.steps]
        failed = [(t, m) for t, r, _, m in self.steps if r == "FAILED"]
        if failed or error:
            lines += ["", "## Failure", "", "```", self.sanitize(failed[0][1] if failed else str(error))[:3000], "```"]
        lines += ["", "## Negative recovery tests", "", "| Test | Case | Asserted |", "| --- | --- | --- |"]
        lines += [f"| {k} | {c} | {a} |" for k, c, a in sorted(self.negatives)]
        lines += ["", "## Full database and image-volume comparisons", "",
                  "Every row of `alembic_version`, `users`, `clothing_items`, `outfits` and `outfit_items`, and every "
                  "entry of the image volume (type, mode, owner, SHA-256), compared with the state captured at the "
                  "named boundary. Contents stay on the runner; only counts and a SHA-256 fingerprint are reported.", "",
                  "| Compared | With the state at | Result | Rows | Files | Fingerprint |", "| --- | --- | --- | --- | --- | --- |"]
        for c in self.comparisons:
            rows = ", ".join(f"{t} {n}" for t, n in c["rows"].items())
            result = "identical" if c["identical"] else f"**{c['differences']} differences**"
            lines.append(f"| {c['context']} | {c['expected']} | {result} | {rows} | {c['files']} | `{c['fingerprint'][:16]}` |")
        if self.perf:
            lines += ["", "## Performance", "", f"_{self.perf['label']}_", "",
                      f"{self.perf['warmup']} warm-up requests (excluded), {self.perf['measured']} measured sequential "
                      "requests per workload; p95 by nearest rank. No latency thresholds.", "",
                      "| Workload | Combinations | Results | Median ms | p95 ms | Min ms | Max ms | Failures | Timeouts "
                      "| CPU % max | Memory MiB max |", "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
            for w in self.perf["workloads"]:
                stats = w.get("docker_stats", {})
                lines.append(f"| {w['name']} | {w['combinations']:,} | {w['expected_results']} | {w.get('median_ms')} | "
                             f"{w.get('p95_ms')} | {w.get('min_ms')} | {w.get('max_ms')} | {w['failures']} | "
                             f"{w['timeouts']} | {stats.get('cpu_percent_max')} | {stats.get('memory_mib_max')} |")
        lines += ["", "## Limitations", "",
                  "- Caddy is never started: HTTPS, certificates and Caddy's loaded runtime configuration aren't "
                  "rehearsed. The api config hash doesn't cover Caddy's runtime configuration. Production HTTPS and "
                  "Caddy acceptance are phase 3.",
                  "- Release step 1's `gh run list` check runs on the operator's machine and isn't rehearsed; the "
                  "release identity is checked against the resolved commit instead.",
                  "- The off-Droplet copy is rehearsed as a local `cp -r` (documented substitution); a real transfer "
                  "off the Droplet remains unverified, as does the production infrastructure.",
                  "- The ordinary N -> N+1 release supports only references with the same Alembic head; migrations "
                  "are rehearsed with the synthetic N+2 and N+2-broken versions.",
                  "- Performance figures are constrained GitHub-runner measurements, not DigitalOcean production ones."]
        text = "\n".join(lines) + "\n"
        (self.results / "summary.md").write_text(self.sanitize(text), encoding="utf-8")
        (self.results / "results.json").write_text(self.sanitize(json.dumps({
            "passed": error is None, "versions": self.sha, "steps": [
                {"step": t, "result": r, "seconds": round(s, 1), "message": m} for t, r, s, m in self.steps],
            "negative_tests": [{"test": k, "case": c, "asserted": a} for k, c, a in sorted(self.negatives)],
            "full_state_comparisons": self.comparisons, "restore_failure_evidence": self.restore_evidence,
        }, indent=1)), encoding="utf-8")

    def run(self):
        error = None
        try:
            self.preflight()
            self.deploy_baseline()
            self.persistence()
            self.normal_release()
            self.schema_release()
            self.broken_release()
            self.standalone()
            self.negative_a()
            self.negative_b()
            self.negative_c()
            self.performance()
        except Exception as exc:  # noqa: BLE001 - reported in the summary, then the job fails
            error = exc
            self.note("REHEARSAL FAILED: " + self.sanitize(f"{type(exc).__name__}: {exc}"))
            self.note(self.sanitize(traceback.format_exc()))
            self.diagnostics()
        self.write_summary(error)
        return 1 if error else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Disposable release rehearsal (never run on production)")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="run the rehearsal")
    run.add_argument("--harness", required=True, help="fixed copy of the candidate README, docs and scripts")
    run.add_argument("--harness-commit", required=True, help="the commit the harness was copied from (must be N+1)")
    run.add_argument("--workspace", required=True, help="the repository checkout the references are resolved in")
    run.add_argument("--results", required=True, help="directory for sanitized, uploadable results")
    run.add_argument("--work", required=True, help="private scratch directory (never uploaded); must not exist")
    run.add_argument("--project", required=True, help="disposable Compose project name")
    run.add_argument("--ownership", required=True, help="record of the resources this run creates; must not exist")
    run.add_argument("--secrets-file", required=True, help="private list of generated secrets; must not exist")
    run.add_argument("--baseline-ref", required=True)
    run.add_argument("--release-ref", required=True)
    clean = commands.add_parser("cleanup", help="remove only the resources recorded in the ownership record")
    clean.add_argument("--ownership", required=True)
    scan = commands.add_parser("scan-artifacts", help="refuse unsafe results before upload")
    scan.add_argument("--results", required=True)
    scan.add_argument("--secrets-file", required=True)
    args = parser.parse_args(argv)
    if args.command == "cleanup":
        problems = cleanup(args.ownership)
        for problem in problems:
            print(f"cleanup: {problem}")
        print("cleanup: done" if not problems else "cleanup: INCOMPLETE")
        return 1 if any(not p.startswith("no ownership record") for p in problems) else 0
    if args.command == "scan-artifacts":
        problems = scan_artifacts(args.results, args.secrets_file)
        for problem in problems:
            print(f"UNSAFE  {problem}")
        print(f"artifact scan: {'passed' if not problems else 'FAILED, nothing may be uploaded'}")
        return 1 if problems else 0
    try:
        rehearsal = Rehearsal(args)
    except (OSError, run_procedure.ProcedureError) as exc:
        print(f"REHEARSAL REFUSED: {type(exc).__name__}: {exc}")
        return 1
    return rehearsal.run()


if __name__ == "__main__":
    sys.exit(main())
