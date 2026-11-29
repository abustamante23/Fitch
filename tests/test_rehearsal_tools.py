"""Tests for the release rehearsal tools in scripts/rehearsal (#15 phase 2).

The rehearsal itself needs a disposable Docker host and runs in .github/workflows/release-rehearsal.yml.
These tests cover what can run anywhere: README procedure extraction and substitution, running a
procedure, persistent fixtures and their snapshots (against a real local server on SQLite), the
end-to-end API check, the benchmark calculations and the synthetic-release helpers.
"""

import argparse
import importlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
import sqlalchemy as sa

from test_api import client  # noqa: F401  (used by the `server` fixture)
from test_smoke_script import server  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "rehearsal"))
sys.path.insert(0, str(ROOT / "scripts"))

import e2e_check  # noqa: E402
import perf_benchmark  # noqa: E402
import rehearse  # noqa: E402
import run_procedure  # noqa: E402
import seed_fixtures  # noqa: E402
import verify_fixtures  # noqa: E402
from smoke_test import Api, Response  # noqa: E402

README_TEXT = (ROOT / "README.md").read_text(encoding="utf-8")


def doc(*blocks):
    """A README-like document: each block is (marker line or None, body lines, indent)."""
    parts = ["# Doc", ""]
    for marker, body, indent in blocks:
        pad = " " * indent
        if marker:
            parts.append(pad + marker)
        parts += [pad + "```bash", *[pad + line for line in body], pad + "```", ""]
    return "\n".join(parts)


# --------------------------------------------------------------------------- #
# Procedure extraction
# --------------------------------------------------------------------------- #


def test_readme_procedures_are_extracted():
    blocks = run_procedure.find_blocks(README_TEXT)
    assert list(blocks) == list(run_procedure.REQUIRED_MARKERS)
    assert blocks["release-start"] == "docker compose up -d --no-build --wait --wait-timeout 180 api && docker compose ps\n"
    # The indented block inside a list item is returned without its indentation.
    assert blocks["backup-resume"] == 'docker compose start api\ncrontab "$RELEASE_DIR/crontab.before"\n'
    assert blocks["rollback"].startswith("bash -euo pipefail /dev/fd/3 < /dev/null 3<<'EOF'\n")
    assert blocks["rollback"].endswith("EOF\n")


STDIN_READER = "cat > /dev/null   # like docker compose exec -T / run, it reads its standard input"


def test_a_script_on_standard_input_is_swallowed_by_a_command_reading_stdin(bash):
    """The README defect found on the runner: the old block form stops silently and still exits 0."""
    old = doc(("<!-- rehearsal: a -->", ["bash -euo pipefail <<'EOF'", "echo first", STDIN_READER, "echo second", "EOF"], 0))
    result = run_procedure.run("a", old, dict(os.environ), {}, required=("a",))
    assert result.ok and "first" in result.output and "second" not in result.output


def test_the_readme_block_form_runs_every_command(bash):
    new = doc(("<!-- rehearsal: a -->", ["bash -euo pipefail /dev/fd/3 < /dev/null 3<<'EOF'", "echo first", STDIN_READER,
                                         "echo second", "false", "echo never", "EOF"], 0))
    result = run_procedure.run("a", new, dict(os.environ), {}, required=("a",))
    assert result.output.split() == ["first", "second"] and not result.ok, "every line runs, and errors still stop it"


def test_extraction_accepts_a_valid_document():
    text = doc(("<!-- rehearsal: a -->", ["echo a"], 0), (None, ["echo unmarked"], 0), ("<!-- rehearsal: b -->", ["echo b"], 2))
    assert run_procedure.find_blocks(text, required=("a", "b")) == {"a": "echo a\n", "b": "echo b\n"}


@pytest.mark.parametrize("text, message", [
    (doc(("<!-- rehearsal: a -->", ["echo a"], 0)), "missing rehearsal markers: b"),
    (doc(("<!-- rehearsal: a -->", ["x"], 0), ("<!-- rehearsal: a -->", ["y"], 0), ("<!-- rehearsal: b -->", ["z"], 0)),
     "duplicate rehearsal marker 'a'"),
    (doc(("<!-- rehearsal: a -->", ["x"], 0), ("<!-- rehearsal: b -->", ["y"], 0), ("<!-- rehearsal: c -->", ["z"], 0)),
     "unknown rehearsal marker 'c'"),
    (doc(("<!--rehearsal: a-->", ["x"], 0), ("<!-- rehearsal: b -->", ["y"], 0)), "malformed rehearsal marker"),
    (doc(("<!-- rehearsal: A_1 -->", ["x"], 0), ("<!-- rehearsal: b -->", ["y"], 0)), "malformed rehearsal marker"),
    ("<!-- rehearsal: a -->\n\n```bash\necho a\n```\n<!-- rehearsal: b -->\n```bash\necho b\n```\n",
     "marker 'a' (line 1) isn't followed by a ```bash block"),
    ("<!-- rehearsal: a -->\n```sh\necho a\n```\n<!-- rehearsal: b -->\n```bash\necho b\n```\n", "isn't followed by a ```bash block"),
    ("<!-- rehearsal: b -->\n```bash\necho b\n```\n<!-- rehearsal: a -->\n```bash\necho a\n", "marker 'a': the ```bash block is never closed"),
    ("<!-- rehearsal: a -->\n```bash\n\n   \n```\n<!-- rehearsal: b -->\n```bash\necho b\n```\n", "marker 'a': the block is empty"),
], ids=["missing", "duplicate", "unknown", "malformed-spacing", "malformed-name", "not-adjacent", "not-bash", "unclosed", "empty"])
def test_extraction_rejects_invalid_documents(text, message):
    with pytest.raises(run_procedure.ProcedureError, match=message.replace("(", r"\(").replace(")", r"\)").replace("`", ".")):
        run_procedure.find_blocks(text, required=("a", "b"))


def test_a_marker_mentioned_inside_text_is_not_a_marker():
    text = "Markers look like `<!-- rehearsal: NAME -->`.\n" + doc(("<!-- rehearsal: a -->", ["x"], 0))
    assert run_procedure.find_blocks(text, required=("a",)) == {"a": "x\n"}


# --------------------------------------------------------------------------- #
# Substitutions
# --------------------------------------------------------------------------- #


def test_allowed_substitutions_are_applied():
    blocks = run_procedure.find_blocks(README_TEXT)
    sha = "a" * 40
    build = run_procedure.render("release-build", blocks["release-build"], {"RELEASE_COMMIT": sha})
    assert build.splitlines()[0] == f"export RELEASE_COMMIT={sha}"
    health = run_procedure.render("release-health", blocks["release-health"], {"BASE_URL": "http://127.0.0.1:8000"})
    assert "https://api.fitch.live" not in health and health.count("http://127.0.0.1:8000/health") == 2
    copy = run_procedure.render("offsite-copy", blocks["offsite-copy"], {"RELEASE_NAME": "20260101T000000Z"})
    assert copy == ("cp -r ~/fitch-releases/20260101T000000Z/backup ./fitch-backup-20260101T000000Z\n"
                    "(cd ./fitch-backup-20260101T000000Z && sha256sum --check --strict SHA256SUMS)\n")
    restore = run_procedure.render("restore-prepare", blocks["restore-prepare"], {"RESTORE_RELEASE_NAME": "R1"})
    assert restore.splitlines()[0].startswith("export RESTORE_FROM=~/fitch-releases/R1/backup ")
    # Blocks without substitutions are returned unchanged.
    assert run_procedure.render("rollback", blocks["rollback"], {}) == blocks["rollback"]


def test_shell_syntax_is_not_a_placeholder():
    block = "cat <<'EOF' > \"$F\"\nx\nEOF\npg_restore < \"$B/db.dump\"\ndiff <(a) <(b)\ncat <<STATE\nSTATE\n"
    assert run_procedure.render("anything", block, {}) == block


@pytest.mark.parametrize("name, block, state, message", [
    ("release-build", "echo <full-approved-commit-sha>\n", {}, r"no value for \{RELEASE_COMMIT\}"),
    ("release-build", "export RELEASE_COMMIT=$(git rev-parse HEAD)\n", {"RELEASE_COMMIT": "x"}, "substitution target not found"),
    ("rollback", "git checkout --detach <approved-commit-sha>\n", {}, "unresolved placeholders: <approved-commit-sha>"),
    ("offsite-copy", "scp -r <user>@<droplet>:fitch-releases/<RELEASE>/backup <other>\n", {"RELEASE_NAME": "R"},
     "unresolved placeholders: <other>"),
], ids=["missing-state", "target-missing", "unknown-placeholder", "leftover-placeholder"])
def test_rejected_substitutions(name, block, state, message):
    with pytest.raises(run_procedure.ProcedureError, match=message):
        run_procedure.render(name, block, state)


def test_every_substitution_target_exists_in_the_readme():
    blocks = run_procedure.find_blocks(README_TEXT)
    for name, pairs in run_procedure.SUBSTITUTIONS.items():
        for old, _ in pairs:
            assert old in blocks[name], (name, old)


# --------------------------------------------------------------------------- #
# Running a procedure
# --------------------------------------------------------------------------- #


@pytest.fixture
def bash():
    path = shutil.which("bash")
    assert path, "bash is required"
    return path


def test_run_captures_state_and_stops_at_the_first_error(tmp_path, bash):
    text = doc(("<!-- rehearsal: a -->", ['export OUT="$PWD/value-$X"', "echo started", "false", "echo never"], 0),
               ("<!-- rehearsal: b -->", ['VALUE="from b"', 'echo "$VALUE"'], 0))
    env = {**os.environ, "X": "1"}
    first = run_procedure.run("a", text, env, {}, capture=("OUT",), cwd=str(tmp_path), required=("a", "b"))
    assert first.returncode != 0 and "started" in first.output and "never" not in first.output
    assert first.state == {}, "no state is recorded from a failed block"
    second = run_procedure.run("b", text, env, {}, capture=("VALUE", "UNSET"), cwd=str(tmp_path), required=("a", "b"))
    assert second.ok and second.output == "from b\n" and second.state == {"VALUE": "from b", "UNSET": ""}


def test_run_masks_secrets_and_tokens(bash):
    secret = "s3cret-value-123"
    jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3OCJ9.c2lnbmF0dXJlLXZhbHVl"
    text = doc(("<!-- rehearsal: a -->", [f"echo password={secret}", f"echo 'Authorization: Bearer {jwt}'", f"echo {jwt}"], 0))
    result = run_procedure.run("a", text, dict(os.environ), {}, secrets=[secret], required=("a",))
    assert result.ok and secret not in result.output and jwt not in result.output
    assert "password=***" in result.output and "Authorization: Bearer ***" in result.output and "***JWT***" in result.output


def test_procedure_text_never_appears_in_a_process_command_line():
    """pgrep -f in the writer check would match a block passed with bash -c; blocks run from a file."""
    source = Path(run_procedure.__file__).read_text(encoding="utf-8")
    assert "[bash_executable(env), str(script_file)]" in source and '"-c"' not in source


# --------------------------------------------------------------------------- #
# Persistent fixtures (real local server, SQLite)
# --------------------------------------------------------------------------- #


class SqlRunner:
    """The rows()/execute() interface of verify_fixtures.PsqlRunner, on the test database."""

    def __init__(self):
        self.engine = importlib.import_module("backend.db").engine

    def rows(self, sql):
        with self.engine.connect() as connection:
            return [dict(row) for row in connection.execute(sa.text(sql)).mappings()]

    def execute(self, sql):
        with self.engine.begin() as connection:
            connection.execute(sa.text(sql))


@pytest.fixture
def seeded(server, tmp_path):  # noqa: F811
    runner = SqlRunner()
    fixtures = seed_fixtures.seed(Api(server), runner)
    reader = verify_fixtures.DirectoryImageReader(tmp_path / "images")
    take = lambda parts=("db", "images", "api"): verify_fixtures.snapshot(  # noqa: E731
        fixtures, runner=runner, reader=reader, api=Api(server), parts=parts)
    return fixtures, runner, take, tmp_path / "images"


def test_fixtures_cover_the_required_cases(seeded):
    fixtures, runner, take, _ = seeded
    snap = take()
    db = snap["db"]
    assert db["counts"] == {"users": 2, "items": 10, "outfits": 3, "outfit_items": 9}
    assert {i["category"] for i in db["items"]} == {"TOP", "BOTTOM", "SHOES", "OUTERWEAR"}
    assert {i["status"] for i in db["items"]} == {"CLEAN", "DIRTY", None}
    legacy_shoes = next(i for i in db["items"] if i["id"] == fixtures["item_ids"]["legacy_shoes"])
    assert [legacy_shoes[c] for c in ("pattern", "formality", "warmth", "waterproof")] == [None] * 4
    assert len(snap["images"]) == 6 and all(len(h) == 64 for h in snap["images"].values())
    assert all("password" not in key for user in db["users"] for key in user)
    user_a = fixtures["users"][0]["email"]
    api_items = {i["id"]: i for i in snap["api"][user_a]["items"]}
    legacy_top = api_items[fixtures["item_ids"]["legacy_top"]]
    assert legacy_top["status"] is None and legacy_top["created_at"] is None
    assert api_items[fixtures["item_ids"]["legacy_shoes"]]["pattern"] == "SOLID", "API default for a NULL pattern"
    casual = next(o for o in snap["api"][user_a]["outfit_details"] if o["id"] == fixtures["outfit_ids"]["casual"])
    ids = fixtures["item_ids"]
    assert casual["item_ids"] == [ids["boots"], ids["polo"], ids["jeans"]], "saved order, not sorted"
    assert [i["id"] for i in casual["items"]] == casual["item_ids"]
    # Ownership: user B's items belong to B only.
    user_b = next(u for u in db["users"] if u["email"] == fixtures["users"][1]["email"])
    assert {i["user_id"] for i in db["items"] if i["name"].startswith("Fixture B")} == {user_b["id"]}


def test_snapshots_are_stable_and_ignore_other_users(seeded, server):  # noqa: F811
    _, _, take, _ = seeded
    first = take()
    assert e2e_check.main(["--base-url", server], out=lambda line: None) == 0  # other users' activity
    assert verify_fixtures.differences(first, take()) == []


def test_altered_database_values_are_detected(seeded):
    fixtures, runner, take, _ = seeded
    before = take(("db",))
    runner.execute(f"UPDATE clothing_items SET primary_color = 'teal' WHERE id = {fixtures['item_ids']['polo']}")
    diff = verify_fixtures.differences(before, take(("db",)))
    assert len(diff) == 1 and diff[0].startswith("/db/items[") and diff[0].endswith("'navy' != 'teal'")


def test_altered_outfit_order_is_detected(seeded):
    fixtures, runner, take, _ = seeded
    before = take()
    outfit = fixtures["outfit_ids"]["casual"]
    runner.execute(f"UPDATE outfit_items SET display_order = 10 - display_order WHERE outfit_id = {outfit}")
    diff = verify_fixtures.differences(before, take())
    assert any(d.startswith("/db/outfit_items") for d in diff)
    assert any("/outfit_details" in d for d in diff), "the API shows the changed order"


def test_altered_legacy_null_is_detected(seeded):
    fixtures, runner, take, _ = seeded
    before = take(("db",))
    runner.execute(f"UPDATE clothing_items SET status = 'CLEAN' WHERE id = {fixtures['item_ids']['legacy_top']}")
    assert any(d.endswith("None != 'CLEAN'") for d in verify_fixtures.differences(before, take(("db",))))


def test_altered_image_contents_are_detected(seeded):
    _, _, take, images = seeded
    before = take()
    key = sorted(before["images"])[0]
    (images / key).write_bytes((images / key).read_bytes() + b"x")
    diff = verify_fixtures.differences(before, take())
    assert f"/images/{key}" in " ".join(diff)
    assert any("/image_sha256/" in d for d in diff), "the downloaded image changed too"


def test_missing_image_file_is_detected(seeded):
    _, _, take, images = seeded
    before = take(("images",))
    key = sorted(before["images"])[0]
    (images / key).unlink()
    assert verify_fixtures.differences(before, take(("images",))) == [f"/images/{key}: {before['images'][key]!r} != 'MISSING'"]


def test_differences_reports_missing_and_extra_entries():
    assert verify_fixtures.differences({"db": {"a": 1, "b": [1, 2]}}, {"db": {"b": [1], "c": 3}}) == [
        "/db/a: missing", "/db/b: 2 entries expected, 1 found", "/db/c: unexpected"]
    assert verify_fixtures.differences({"db": 1}, {}) == ["/db: 1 != None"]


def test_volume_hash_output_is_parsed():
    text = f"{'a' * 64}  abc.png\n{'b' * 64} *def.jpg\nMISSING  ghi.webp\n"
    assert verify_fixtures._parse_hashes(text) == {"abc.png": "a" * 64, "def.jpg": "b" * 64, "ghi.webp": "MISSING"}


# --------------------------------------------------------------------------- #
# End-to-end check
# --------------------------------------------------------------------------- #


def test_e2e_check_passes_and_cleans_up(server):  # noqa: F811
    lines = []
    assert e2e_check.main(["--base-url", server], out=lines.append) == 0, "\n".join(lines[-20:])
    assert lines[-1] == "end-to-end: 72 checks passed"  # update when checks are added
    covered = "\n".join(lines)
    for status in ("-> 401", "-> 404", "-> 409", "-> 413", "-> 415", "-> 422", "-> 400", "-> 204", "-> 304"):
        assert status in covered, status
    remaining = SqlRunner().rows("SELECT count(*) AS n FROM clothing_items")[0]["n"]
    assert remaining == 0 and SqlRunner().rows("SELECT count(*) AS n FROM outfits")[0]["n"] == 0


def test_e2e_check_fails_on_a_wrong_expectation_and_still_cleans_up(server, monkeypatch):  # noqa: F811
    monkeypatch.setattr(e2e_check, "MAX_UPLOAD_BYTES", 1024)  # the 413 detail no longer matches
    lines = []
    assert e2e_check.main(["--base-url", server], out=lines.append) == 1
    assert lines[-1] == "FAIL  SmokeFailure: upload over the size limit: expected HTTP 413, got HTTP 200"
    assert SqlRunner().rows("SELECT count(*) AS n FROM clothing_items")[0]["n"] == 0


# --------------------------------------------------------------------------- #
# Benchmark calculations
# --------------------------------------------------------------------------- #


def test_nearest_rank_percentile():
    values = list(range(1, 21))
    assert perf_benchmark.nearest_rank(values, 95) == 19
    assert perf_benchmark.nearest_rank(values, 50) == 10
    assert perf_benchmark.nearest_rank(values, 100) == 20
    assert perf_benchmark.nearest_rank([7.0], 95) == 7.0
    assert perf_benchmark.nearest_rank([5, 1, 4, 2, 3], 95) == 5
    with pytest.raises(ValueError):
        perf_benchmark.nearest_rank([], 95)


def test_summary_statistics():
    summary = perf_benchmark.summarize([float(v) for v in range(20, 0, -1)], failures=0, timeouts=0)
    assert summary == {"count": 20, "failures": 0, "timeouts": 0, "min_ms": 1.0, "median_ms": 10.5,
                       "p95_ms": 19.0, "max_ms": 20.0}


def test_measure_excludes_warm_up_and_counts_failures_and_timeouts():
    ticks = iter(range(1000))
    clock = lambda: next(ticks) / 1000  # noqa: E731  every reading is 1 ms later
    outcomes = iter(["ok", "ok"] + ["ok"] * 17 + ["timeout", "bad", "ok"])

    def send():
        value = next(outcomes)
        if value == "timeout":
            raise TimeoutError("timed out")
        return value

    result = perf_benchmark.measure(send, lambda r: None if r == "ok" else "wrong", warmup=2, measured=20, clock=clock)
    assert result["count"] == 18 and result["failures"] == 2 and result["timeouts"] == 1
    assert result["min_ms"] == result["max_ms"] == 1.0
    assert result["errors"] == ["timeout: timed out", "wrong"]


def test_generation_check_validates_structure():
    def response(outfits, status=200):
        return Response(status, {}, __import__("json").dumps(outfits).encode())

    def outfit(score, t, b, s):
        return {"score": score, "top_id": t, "bottom_id": b, "shoes_id": s, "item_ids": [t, b, s],
                "items": [{"id": t}, {"id": b}, {"id": s}]}

    good = [outfit(10 - n, 1, 2, 3 + n) for n in range(10)]
    check = perf_benchmark.generation_check(10)
    assert check(response(good)) is None
    assert check(response(good[:9])) == "9 results, expected 10"
    assert check(response(good, status=500)) == "HTTP 500, expected 200"
    assert check(response(list(reversed(good)))) == "outfits are not in ranking order"
    broken = [dict(o) for o in good]
    broken[0]["item_ids"] = [3, 2, 1]
    assert check(response(broken)) == "item_ids/items don't match top_id, bottom_id, shoes_id"
    assert check(response([{"score": 1}] * 10)) == "malformed outfit"


def test_benchmark_workloads_match_the_approved_sizes():
    combos = [t * b * s for t, b, s in perf_benchmark.WORKLOADS]
    assert combos == [150, 1000, 3600, 15000, 100000]
    assert all(a <= b for w1, w2 in zip(perf_benchmark.WORKLOADS, perf_benchmark.WORKLOADS[1:]) for a, b in zip(w1, w2))
    assert perf_benchmark.WARMUP >= 1 and perf_benchmark.MEASURED == 20
    assert "Not a DigitalOcean production measurement" in perf_benchmark.LABEL


def test_docker_stats_parsing():
    assert perf_benchmark.parse_percent("12.5%") == 12.5 and perf_benchmark.parse_percent("--") is None
    assert perf_benchmark.parse_bytes("150.2MiB ") == 150.2 * 2**20
    assert perf_benchmark.parse_bytes("1.5GiB") == 1.5 * 2**30 and perf_benchmark.parse_bytes("12kB") == 12000
    assert perf_benchmark.parse_bytes("n/a") is None


def test_benchmark_run_against_a_local_server(server, monkeypatch):  # noqa: F811
    monkeypatch.setattr(perf_benchmark, "WORKLOADS", [(2, 2, 1), (3, 2, 2)])
    monkeypatch.setattr(perf_benchmark, "WARMUP", 1)
    monkeypatch.setattr(perf_benchmark, "MEASURED", 3)
    results = perf_benchmark.run(Api(server), out=lambda line: None)
    assert [(w["combinations"], w["expected_results"], w["count"], w["failures"]) for w in results["workloads"]] == [
        (4, 4, 3, 0), (12, 10, 3, 0)]


# --------------------------------------------------------------------------- #
# Synthetic releases and safety checks
# --------------------------------------------------------------------------- #


def migration_sources():
    return [p.read_text(encoding="utf-8") for p in (ROOT / "alembic" / "versions").glob("*.py")]


def test_alembic_head_is_found_from_migration_files():
    revisions = rehearse.migration_revisions(migration_sources())
    assert rehearse.single_head(revisions) == "20261124_0003"
    with pytest.raises(rehearse.RehearsalFailure, match="exactly one Alembic head"):
        rehearse.single_head({"a": None, "b": "a", "c": "a"})


def test_synthetic_migrations_are_valid_and_chain_onto_the_head():
    for template, revision in ((rehearse.SEASON_MIGRATION, "rehearsal_n2_season"),
                               (rehearse.BROKEN_MIGRATION, "rehearsal_n2_broken")):
        source = template.format(down="20261124_0003")
        compile(source, "synthetic.py", "exec")
        revisions = rehearse.migration_revisions(migration_sources() + [source])
        assert rehearse.single_head(revisions) == revision
    assert "raise RuntimeError(\"rehearsal: deliberate migration failure\")" in rehearse.BROKEN_MIGRATION
    assert "UPDATE clothing_items SET notes = 'REHEARSAL-BROKEN'" in rehearse.BROKEN_MIGRATION


def test_model_anchor_for_the_synthetic_column_exists_once():
    assert (ROOT / "backend" / "models.py").read_text(encoding="utf-8").replace("\r\n", "\n").count(rehearse.MODEL_ANCHOR) == 1


def test_walkthrough_block_is_found():
    import re

    text = (ROOT / "docs" / "api.md").read_text(encoding="utf-8").replace("\r\n", "\n")
    match = re.search(r"```bash\n(# walkthrough\n.*?)```", text, re.S)
    assert match and "rm -f walkthrough.jpg" in match.group(1)
    assert not run_procedure.PLACEHOLDER.findall(match.group(1))


def run_args(tmp_path, project="fitch-rehearsal-1-1"):
    harness = tmp_path / "harness"
    harness.mkdir(exist_ok=True)
    shutil.copy(ROOT / "README.md", harness / "README.md")
    return ["run", "--harness", str(harness), "--harness-commit", "0" * 40, "--workspace", str(ROOT),
            "--results", str(tmp_path / "results"), "--work", str(tmp_path / "work"), "--project", project,
            "--ownership", str(tmp_path / "ownership.json"), "--secrets-file", str(tmp_path / "secrets.json"),
            "--baseline-ref", "main", "--release-ref", "main"]


def test_rehearsal_refuses_to_run_without_the_disposable_host_flag(tmp_path, monkeypatch):
    monkeypatch.delenv("REHEARSAL_DISPOSABLE_HOST", raising=False)
    assert rehearse.main(run_args(tmp_path)) == 1
    summary = (tmp_path / "results" / "summary.md").read_text(encoding="utf-8")
    assert "**Result: FAILED**" in summary and "REHEARSAL_DISPOSABLE_HOST isn't yes" in summary
    own = json.loads((tmp_path / "ownership.json").read_text(encoding="utf-8"))
    assert not own["verified"] and not own["home_fitch"] and not own["crontab"]


# --------------------------------------------------------------------------- #
# F03: cleanup removes only what the run created
# --------------------------------------------------------------------------- #


class Recorder:
    """Stands in for docker and crontab: records commands, lists ``resources`` until they're removed."""

    def __init__(self, resources=None):
        self.commands, self.resources = [], {k: list(v) for k, v in (resources or {}).items()}

    def __call__(self, args):
        self.commands.append(args)
        if args[:2] == ["crontab", "-l"]:
            return (0 if self.resources.get("crontab") else 1), ""
        if args[:2] == ["crontab", "-r"]:
            self.resources["crontab"] = []
            return 0, ""
        if "--quiet" in args:  # a listing
            kind = "container" if args[1] == "ps" else args[1]
            if "name=" in " ".join(args):
                kind = "named-volume"
            return 0, "\n".join(self.resources.get(kind, []))
        if args[1] in ("rm", "volume", "network"):
            removed = set(args[3:]) if args[1] != "rm" else set(args[3:])
            for kind in self.resources:
                self.resources[kind] = [r for r in self.resources[kind] if r not in removed]
        return 0, ""


@pytest.fixture
def fake_home(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(rehearse.Path, "home", classmethod(lambda cls: home))
    return home


def test_refused_run_preserves_a_pre_existing_deployment(tmp_path, fake_home, monkeypatch):
    monkeypatch.setenv("REHEARSAL_DISPOSABLE_HOST", "yes")
    (fake_home / "Fitch").mkdir()
    (fake_home / "Fitch" / ".env").write_text("POSTGRES_PASSWORD=real\n", encoding="utf-8")
    (fake_home / "fitch-releases").mkdir()
    assert rehearse.main(run_args(tmp_path)) == 1
    summary = (tmp_path / "results" / "summary.md").read_text(encoding="utf-8")
    assert "~/Fitch or ~/fitch-releases already exists" in summary
    recorder = Recorder({"container": ["c1"], "volume": ["v1"], "crontab": ["x"]})
    problems = rehearse.cleanup(tmp_path / "ownership.json", home=fake_home, run=recorder)
    assert problems == []
    assert (fake_home / "Fitch" / ".env").read_text(encoding="utf-8") == "POSTGRES_PASSWORD=real\n"
    assert (fake_home / "fitch-releases").is_dir()
    assert recorder.commands == [], "nothing may be listed or removed for an unverified run"
    # The run's own private files were created by it, so they are removed.
    assert not (tmp_path / "work").exists() and not (tmp_path / "secrets.json").exists()


def owned_record(tmp_path, project="fitch-rehearsal-7-1", **flags):
    record = tmp_path / "ownership.json"
    own = rehearse.Ownership(record, project=project, create=True)
    for flag in flags.get("claim", ()):
        own.claim(flag)
    for key, value in flags.get("lists", ()):
        own.claim(key, value)
    return record


def test_cleanup_removes_only_owned_resources(tmp_path, fake_home):
    for name in ("Fitch", "fitch-releases"):
        (fake_home / name / "sub").mkdir(parents=True)
    (fake_home / "other").mkdir()
    project = "fitch-rehearsal-7-1"
    record = owned_record(tmp_path, project, claim=("verified", "home_fitch", "releases", "crontab"),
                          lists=(("staging_volumes", f"{project}_image_restore_20260101T000000Z"),
                                 ("staging_volumes", "someone-elses-volume"),
                                 ("image_tags", "fitch-api-rollback:20260101T000000Z"), ("image_ids", "sha256:abc")))
    recorder = Recorder({"container": ["c1", "c2"], "volume": ["v1"], "network": ["n1"], "crontab": ["x"]})
    assert rehearse.cleanup(record, home=fake_home, run=recorder) == []
    assert not (fake_home / "Fitch").exists() and not (fake_home / "fitch-releases").exists()
    assert (fake_home / "other").is_dir()
    issued = [" ".join(c) for c in recorder.commands]
    assert "docker rm --force c1 c2" in issued and "docker volume rm --force v1" in issued
    assert "docker network rm n1" in issued and "crontab -r" in issued
    assert f"docker volume rm --force {project}_image_restore_20260101T000000Z" in issued
    assert not any("someone-elses-volume" in c for c in issued), "only this project's staging volumes"
    assert "docker image rm --force fitch-api-rollback:20260101T000000Z" in issued
    assert any(f"label=com.docker.compose.project={project}" in c for c in issued)


def test_cleanup_reports_resources_left_behind(tmp_path, fake_home):
    record = owned_record(tmp_path, claim=("verified",))
    stubborn =lambda args: (0, "stuck") if "--quiet" in args else (1, "")  # noqa: E731
    problems = rehearse.cleanup(record, home=fake_home, run=stubborn)
    assert "could not remove containers of fitch-rehearsal-7-1" in problems
    assert any(p.startswith("left after cleanup") for p in problems)


@pytest.mark.parametrize("project", ["fitch", "fitch-rehearsal", "production", "fitch-rehearsal-1-1; rm -rf /"])
def test_cleanup_never_touches_a_non_rehearsal_project(tmp_path, fake_home, project):
    record = owned_record(tmp_path, project, claim=("verified",))
    recorder = Recorder({"container": ["c1"]})
    assert rehearse.cleanup(record, home=fake_home, run=recorder) == []
    assert recorder.commands == []


def test_cleanup_without_an_ownership_record_removes_nothing(tmp_path, fake_home):
    (fake_home / "Fitch").mkdir()
    recorder = Recorder({"container": ["c1"]})
    assert rehearse.cleanup(tmp_path / "missing.json", home=fake_home, run=recorder) == [
        "no ownership record: nothing was removed"]
    assert (fake_home / "Fitch").is_dir() and recorder.commands == []


def test_ownership_record_is_never_reused(tmp_path):
    owned_record(tmp_path)
    with pytest.raises(FileExistsError):
        rehearse.Ownership(tmp_path / "ownership.json", project="fitch-rehearsal-8-1", create=True)


# --------------------------------------------------------------------------- #
# F04: artifact contents are verified before upload
# --------------------------------------------------------------------------- #

SYNTHETIC = {"pg": "pgPassw0rd-synthetic-1", "jwt": "jwtSecret-synthetic-0123456789abcdef", "user": "Fx-userpass-synthetic"}
SAMPLE_JWT = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3OCJ9.c2lnbmF0dXJlLXZhbHVl"


@pytest.fixture
def results(tmp_path):
    folder = tmp_path / "results"
    (folder / "procedures").mkdir(parents=True)
    (folder / "summary.md").write_text("# ok\nPOSTGRES_PASSWORD=***\nAuthorization: Bearer ***\n", encoding="utf-8")
    (folder / "results.json").write_text('{"passed": true}', encoding="utf-8")
    (folder / "procedures" / "001-identify.log").write_text(
        "DATABASE_URL: postgresql+psycopg://fitch:***@db:5432/fitch\nfingerprint 3f2a\n", encoding="utf-8")
    secrets_file = tmp_path / "secrets.json"
    secrets_file.write_text(json.dumps(list(SYNTHETIC.values())), encoding="utf-8")
    return folder, secrets_file


def test_sanitized_results_pass_the_artifact_scan(results):
    assert rehearse.scan_artifacts(*results) == []


@pytest.mark.parametrize("name, content, finding", [
    ("procedures/002-x.log", f"password={SYNTHETIC['pg']}", "contains a generated secret"),
    ("summary.md", f"key {SYNTHETIC['jwt']}", "contains a generated secret"),
    ("procedures/003-x.log", f"login {SYNTHETIC['user']}", "contains a generated secret"),
    ("procedures/004-x.log", "Authorization: Bearer abcdef0123456789", "contains a bearer token"),
    ("procedures/005-x.log", f"token {SAMPLE_JWT}", "contains a JWT"),
    ("procedures/006-x.log", "postgresql+psycopg://fitch:hunter22@db:5432/fitch", "contains a credential-bearing URL"),
    ("procedures/007-x.log", "$argon2id$v=19$m=65536,t=3,p=4$c2FsdA$aGFzaA", "contains a password hash"),
    ("procedures/008-x.log", "JWT_SECRET_KEY=abcdefgh", "contains a secret assignment"),
    ("procedures/009-x.txt", "FITCH_SMOKE_PASSWORD: s3cr3t!", "contains a secret assignment"),
], ids=["pg-password", "jwt-secret", "user-password", "bearer", "jwt", "url", "argon2", "env-line", "smoke-env"])
def test_unsafe_content_is_refused(results, name, content, finding):
    folder, secrets_file = results
    (folder / name).write_text(content, encoding="utf-8")
    problems = rehearse.scan_artifacts(folder, secrets_file)
    assert problems == [f"{name}: {finding}"]
    assert not any(SYNTHETIC["pg"] in p or "hunter22" in p for p in problems), "findings never echo the secret"


@pytest.mark.parametrize("name", ["db.dump", "procedures/backup.env", "env", "backup/images.tar.gz", "snapshot.json",
                                  "procedures/001-identify.sh"])
def test_files_outside_the_allowlist_are_refused(results, name):
    folder, secrets_file = results
    (folder / name).parent.mkdir(parents=True, exist_ok=True)
    (folder / name).write_bytes(b"harmless")
    assert rehearse.scan_artifacts(folder, secrets_file) == [f"{name}: not an allowed artifact file"]


def test_binary_content_and_missing_secret_list_are_refused(results, tmp_path):
    folder, secrets_file = results
    (folder / "procedures" / "010-x.log").write_bytes(b"\xff\xfe\x00binary")
    assert rehearse.scan_artifacts(folder, secrets_file) == ["procedures/010-x.log: not UTF-8 text"]
    assert rehearse.scan_artifacts(folder, tmp_path / "nope.json") == [
        "the list of generated secrets is missing or unreadable: refusing to upload"]


def test_procedure_output_sanitized_by_the_rehearsal_passes_the_scan(results, bash):
    folder, secrets_file = results
    text = doc(("<!-- rehearsal: a -->", [f"echo POSTGRES_PASSWORD={SYNTHETIC['pg']}", f"echo 'Authorization: Bearer {SAMPLE_JWT}'",
                                          f"echo {SYNTHETIC['user']}"], 0))
    result = run_procedure.run("a", text, dict(os.environ), {}, secrets=list(SYNTHETIC.values()), required=("a",))
    (folder / "procedures" / "011-a.log").write_text(result.output, encoding="utf-8")
    assert result.ok and rehearse.scan_artifacts(folder, secrets_file) == []


def test_scan_command_exit_code(results):
    folder, secrets_file = results
    assert rehearse.main(["scan-artifacts", "--results", str(folder), "--secrets-file", str(secrets_file)]) == 0
    (folder / "db.dump").write_bytes(b"x")
    assert rehearse.main(["scan-artifacts", "--results", str(folder), "--secrets-file", str(secrets_file)]) == 1


def test_secrets_are_persisted_for_the_scan(tmp_path, monkeypatch):
    monkeypatch.delenv("REHEARSAL_DISPOSABLE_HOST", raising=False)
    args = argparse.Namespace(
        harness=str(tmp_path / "harness"), results=str(tmp_path / "results"), work=str(tmp_path / "work"),
        workspace=str(ROOT), project="fitch-rehearsal-1-1", ownership=str(tmp_path / "own.json"),
        secrets_file=str(tmp_path / "secrets.json"))
    run_args(tmp_path)  # creates the harness README
    instance = rehearse.Rehearsal(args)
    instance.prepare_private_files()
    instance.add_secret("first-secret-value", "second-secret-value")
    assert json.loads((tmp_path / "secrets.json").read_text(encoding="utf-8")) == ["first-secret-value", "second-secret-value"]
    with pytest.raises(rehearse.RehearsalFailure, match="already exists"):
        rehearse.Rehearsal(args.__class__(**{**vars(args), "ownership": str(tmp_path / "own2.json")})).prepare_private_files()


# --------------------------------------------------------------------------- #
# F05: reference selection is validated before anything is deployed
# --------------------------------------------------------------------------- #


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True,
                          env={**os.environ, **rehearse.SYNTHETIC_IDENTITY}).stdout.strip()


def migration(revision, down):
    return f'revision = "{revision}"\ndown_revision = {down!r}\n'


@pytest.fixture
def history(tmp_path):
    """phase1 -> same_head (no migration) -> migrating (adds revision b)."""
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "--quiet")
    versions = repo / "alembic" / "versions"
    versions.mkdir(parents=True)
    commits = {}
    for name, files in (("phase1", {"a.py": migration("a", None)}), ("same_head", {"notes.txt": "x"}),
                        ("migrating", {"b.py": migration("b", "a")})):
        for file, content in files.items():
            (versions / file if file.endswith(".py") else repo / file).write_text(content, encoding="utf-8")
        git(repo, "add", "-A")
        git(repo, "commit", "--quiet", "-m", name)
        commits[name] = git(repo, "rev-parse", "HEAD")
    return repo, commits


def references(repo, baseline, release, monkeypatch, phase1):
    monkeypatch.setattr(rehearse, "PHASE1_COMMIT", phase1)
    instance = rehearse.Rehearsal.__new__(rehearse.Rehearsal)
    instance.workspace, instance.deploy, instance.home = repo, repo / "missing", repo
    instance.env, instance.secrets = dict(os.environ), []
    instance.args = argparse.Namespace(baseline_ref=baseline, release_ref=release, harness_commit=release)
    return instance


def test_references_with_the_same_alembic_head_are_accepted(history, monkeypatch):
    repo, c = history
    instance = references(repo, c["phase1"], c["same_head"], monkeypatch, c["phase1"])
    assert instance.validate_references() == (c["phase1"], c["same_head"], "a")


def test_references_with_different_alembic_heads_are_rejected(history, monkeypatch):
    repo, c = history
    instance = references(repo, c["phase1"], c["migrating"], monkeypatch, c["phase1"])
    with pytest.raises(rehearse.RehearsalFailure, match=r"different Alembic heads \(a -> b\)"):
        instance.validate_references()


def test_release_must_descend_from_the_baseline(history, monkeypatch):
    repo, c = history
    instance = references(repo, c["same_head"], c["phase1"], monkeypatch, c["phase1"])
    with pytest.raises(rehearse.RehearsalFailure, match="doesn't descend from the baseline"):
        instance.validate_references()


def test_baseline_must_contain_phase_1(history, monkeypatch):
    repo, c = history
    instance = references(repo, c["phase1"], c["same_head"], monkeypatch, c["same_head"])
    with pytest.raises(rehearse.RehearsalFailure, match="must contain #15 phase 1"):
        instance.validate_references()


# --------------------------------------------------------------------------- #
# F01: full database and image-volume state
# --------------------------------------------------------------------------- #


def test_full_state_covers_every_table_and_file(seeded, server):  # noqa: F811
    fixtures, runner, _, images = seeded
    assert e2e_check.main(["--base-url", server], out=lambda line: None) == 0  # non-fixture users too
    reader = verify_fixtures.DirectoryImageReader(images)
    state = verify_fixtures.full_state(runner, reader)
    assert list(state["db"]) == ["alembic_version", "users", "clothing_items", "outfits", "outfit_items"]
    assert state["db"]["alembic_version"] == [{"version_num": "20261124_0003"}]
    assert len(state["db"]["users"]) == 4 and all("password_hash" in u for u in state["db"]["users"])
    assert [r["id"] for r in state["db"]["clothing_items"]] == sorted(r["id"] for r in state["db"]["clothing_items"])
    assert sum(1 for e in state["volume"].values() if e["type"] == "f") == 6
    described = verify_fixtures.describe(state)
    assert described["rows"] == {"alembic_version": 1, "users": 4, "clothing_items": 10, "outfits": 3, "outfit_items": 9}
    assert described["files"] == 6 and len(described["fingerprint"]) == 64
    assert "argon2" not in json.dumps(described), "the description never contains row values"
    assert verify_fixtures.describe(verify_fixtures.full_state(runner, reader)) == described, "deterministic"


def test_full_state_detects_changes_outside_the_fixtures_without_reporting_values(seeded, server):  # noqa: F811
    fixtures, runner, _, images = seeded
    assert e2e_check.main(["--base-url", server], out=lambda line: None) == 0
    reader = verify_fixtures.DirectoryImageReader(images)
    before = verify_fixtures.full_state(runner, reader)
    fixture_emails = {u["email"] for u in fixtures["users"]}
    other = next(u for u in before["db"]["users"] if u["email"] not in fixture_emails)
    runner.execute(f"UPDATE users SET password_hash = 'changed' WHERE id = {other['id']}")
    (images / "stray.png").write_bytes(b"orphan")
    diff = verify_fixtures.differences(before, verify_fixtures.full_state(runner, reader), values=False)
    assert any(d.startswith("/db/users[") and d.endswith("/password_hash: differs") for d in diff)
    assert "/volume/stray.png: unexpected" in diff
    assert not any(other["password_hash"] in d or "changed" in d for d in diff)


def test_volume_inventory_is_parsed():
    text = ("d 750 10001 0 .\nf 640 10001 0 ./a.png\nf 640 10001 0 ./b.jpg\n--\n"
            f"{'a' * 64}  a.png\n{'b' * 64}  b.jpg\n")
    assert verify_fixtures.parse_inventory(text) == {
        ".": {"type": "d", "mode": "750", "uid": "10001", "gid": "0"},
        "a.png": {"type": "f", "mode": "640", "uid": "10001", "gid": "0", "sha256": "a" * 64},
        "b.jpg": {"type": "f", "mode": "640", "uid": "10001", "gid": "0", "sha256": "b" * 64},
    }
    assert verify_fixtures.parse_inventory("d 750 10001 0 .\n--\n") == {
        ".": {"type": "d", "mode": "750", "uid": "10001", "gid": "0"}}
    with pytest.raises(ValueError):
        verify_fixtures.parse_inventory("d 750 10001 0 .\n")


@pytest.mark.parametrize("ref", ["-n", "a..b", "main;rm -rf /", "$(id)", "", "x" * 201, "refs heads"])
def test_unsafe_references_are_rejected(ref):
    instance = rehearse.Rehearsal.__new__(rehearse.Rehearsal)
    with pytest.raises(rehearse.RehearsalFailure, match="invalid reference"):
        instance.resolve(ref, "release_ref")
