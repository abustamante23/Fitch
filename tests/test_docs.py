"""Keep docs/api.md and README.md in step with the code (issue #14).

The application's registered routes, their status codes, authentication dependencies and
Pydantic schemas are the source of truth. The documentation conventions these tests rely on:

- Each endpoint in docs/api.md has a heading "### <METHOD> <path>", using FastAPI's path template,
  followed by "**Authentication:** required|none" and "**Success:** `<code>`" lines.
- JSON examples are fenced as ```json request / response / error / item.
- README.md "Environment variables" has a table row per variable (or group of related variables),
  whose first cell lists the names: "| `NAME` |" or "| `NAME_1`, `NAME_2` |".

Framework routes (/docs, /redoc, /openapi.json, /docs/oauth2-redirect) aren't API endpoints and are
not expected in docs/api.md.
"""

import collections
import json
import re
from pathlib import Path

import pytest
from fastapi import params
from fastapi.routing import APIRoute
from pydantic import TypeAdapter

from test_api import TEST_JWT_SECRET, build_test_client

ROOT = Path(__file__).resolve().parents[1]
API_DOC = ROOT / "docs" / "api.md"
README = ROOT / "README.md"
METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE"}
ENDPOINT_HEADING = re.compile(r"^### (GET|POST|PUT|PATCH|DELETE) (/\S*)\s*$", re.M)
FENCE = re.compile(r"^```json(?: (\w+))?\n(.*?)^```", re.M | re.S)


@pytest.fixture
def app(monkeypatch, tmp_path):
    """The application as configured for tests (no database access is needed)."""
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'docs.db'}")
    monkeypatch.setenv("JWT_SECRET_KEY", TEST_JWT_SECRET)
    monkeypatch.setenv("IMAGE_STORAGE_DIR", str(tmp_path / "images"))
    monkeypatch.delenv("IMAGE_STORAGE_REQUIRE_MOUNT", raising=False)
    monkeypatch.delenv("MAX_IMAGE_UPLOAD_BYTES", raising=False)
    return build_test_client().app


def iter_api_routes(routes):
    """Every APIRoute, whether FastAPI copies included routes into the app (older versions) or
    keeps included routers as wrapper objects (newer versions)."""
    for route in routes:
        if isinstance(route, APIRoute):
            yield route
        elif hasattr(route, "original_router"):
            yield from iter_api_routes(route.original_router.routes)
        elif hasattr(route, "routes"):
            yield from iter_api_routes(route.routes)


def operations(app):
    """{(METHOD, path): APIRoute} for every documented-API operation of the app."""
    result = {}
    for route in iter_api_routes(app.routes):
        # path_format drops convertors ("/items/{item_id:int}" -> "/items/{item_id}"), as OpenAPI does.
        for method in route.methods & METHODS:
            key = (method, route.path_format)
            assert key not in result, f"route registered twice: {method} {route.path_format}"
            result[key] = route
    return result


def requires_auth(route):
    def walk(dependant):
        for dependency in dependant.dependencies:
            if getattr(dependency.call, "__name__", "") == "get_current_user" or walk(dependency):
                return True
        return False

    return walk(route.dependant)


def json_body(route):
    """True if the route takes a JSON request body (not a multipart/form body)."""
    return route.body_field is not None and not isinstance(route.body_field.field_info, params.Form)


def success_code(route):
    return route.status_code or 200


def doc_sections(text):
    """{(METHOD, path): section text} for each endpoint heading, up to the next ## or ### heading."""
    sections = {}
    for match in ENDPOINT_HEADING.finditer(text):
        rest = text[match.end():]
        end = re.search(r"^#{2,3} ", rest, re.M)
        sections[(match.group(1), match.group(2))] = rest[: end.start() if end else len(rest)]
    return sections


@pytest.fixture(scope="module")
def api_doc():
    return API_DOC.read_text(encoding="utf-8")


# --------------------------------------------------------------------------- #
# Route coverage
# --------------------------------------------------------------------------- #


def test_route_discovery_matches_openapi(app):
    """The route walker sees exactly the operations FastAPI publishes in its OpenAPI schema."""
    published = {(method.upper(), path) for path, item in app.openapi()["paths"].items() for method in item}
    assert set(operations(app)) == published


def test_every_route_is_documented_exactly_once(app, api_doc):
    documented = [(m.group(1), m.group(2)) for m in ENDPOINT_HEADING.finditer(api_doc)]
    duplicates = [op for op, count in collections.Counter(documented).items() if count > 1]
    assert not duplicates, f"documented more than once: {duplicates}"

    actual = set(operations(app))
    missing = sorted(actual - set(documented))
    unknown = sorted(set(documented) - actual)
    assert not missing, f"routes missing from docs/api.md: {missing}"
    assert not unknown, f"docs/api.md documents routes that don't exist: {unknown}"


def test_endpoint_summary_table_matches_routes(app, api_doc):
    rows = re.findall(r"^\| (GET|POST|PUT|PATCH|DELETE) \| `(/[^`]*)` \| (required|none) \| `(\d{3})` \|", api_doc, re.M)
    ops = operations(app)
    assert sorted((m, p) for m, p, _, _ in rows) == sorted(ops), "summary table rows != routes"
    for method, path, auth, code in rows:
        route = ops[(method, path)]
        assert (auth == "required") == requires_auth(route), f"{method} {path}: authentication column"
        assert int(code) == success_code(route), f"{method} {path}: success column"


# --------------------------------------------------------------------------- #
# Per-endpoint metadata
# --------------------------------------------------------------------------- #


def test_documented_status_codes_and_authentication(app, api_doc):
    ops = operations(app)
    for op, section in doc_sections(api_doc).items():
        route = ops[op]
        auth = re.search(r"^\*\*Authentication:\*\* (required|none)\s*$", section, re.M)
        success = re.search(r"^\*\*Success:\*\* `(\d{3})`", section, re.M)
        assert auth, f"{op}: no **Authentication:** line"
        assert success, f"{op}: no **Success:** line"
        assert (auth.group(1) == "required") == requires_auth(route), f"{op}: authentication is wrong"
        assert int(success.group(1)) == success_code(route), f"{op}: success status is wrong"


def test_request_examples_match_request_schemas(app, api_doc):
    ops = operations(app)
    documented_bodies = set()
    for op, section in doc_sections(api_doc).items():
        for kind, body in FENCE.findall(section):
            if kind != "request":
                continue
            route = ops[op]
            assert json_body(route), f"{op}: request example for a route without a JSON body"
            TypeAdapter(route.body_field.field_info.annotation).validate_python(json.loads(body))
            documented_bodies.add(op)
    json_body_routes = {op for op, route in ops.items() if json_body(route)}
    assert json_body_routes <= documented_bodies, f"JSON body without a request example: {sorted(json_body_routes - documented_bodies)}"


def test_response_examples_match_response_schemas(app, api_doc):
    ops = operations(app)
    checked = 0
    for op, section in doc_sections(api_doc).items():
        for kind, body in FENCE.findall(section):
            if kind != "response":
                continue
            data = json.loads(body)
            model = ops[op].response_model
            if model is not None:
                TypeAdapter(model).validate_python(data)
                checked += 1
    assert checked >= 8


def test_item_and_error_examples_are_valid(api_doc):
    from backend.schemas import ClothingItemRead

    kinds = collections.Counter()
    for kind, body in FENCE.findall(api_doc):
        data = json.loads(body)  # every JSON example must at least parse
        kinds[kind] += 1
        if kind == "item":
            ClothingItemRead.model_validate(data)
        elif kind == "error":
            assert isinstance(data["detail"], (str, list))
            for entry in data["detail"] if isinstance(data["detail"], list) else []:
                assert {"type", "loc", "msg"} <= set(entry)
    assert kinds["item"] >= 1 and kinds["error"] >= 1


# --------------------------------------------------------------------------- #
# Environment variables
# --------------------------------------------------------------------------- #


def configured_variables():
    """Variables the code, Compose file and .env.example actually use."""
    names = set()
    python_files = [*ROOT.joinpath("backend").glob("*.py"), ROOT / "alembic" / "env.py",
                    *ROOT.joinpath("tests").glob("*.py"), *ROOT.joinpath(".github", "scripts").glob("*.py"),
                    *ROOT.joinpath("scripts").rglob("*.py")]
    read = re.compile(r"""(?:getenv|environ\.get|env\.get)\(\s*["']([A-Z][A-Z0-9_]+)["']|environ\[\s*["']([A-Z][A-Z0-9_]+)["']\s*\]""")
    for path in python_files:
        if path.name == "test_docs.py":
            continue
        for match in read.finditer(path.read_text(encoding="utf-8")):
            names.add(match.group(1) or match.group(2))
    names |= set(re.findall(r"\$\{([A-Z][A-Z0-9_]+)", (ROOT / "compose.yaml").read_text(encoding="utf-8")))
    names |= set(re.findall(r"^#?\s*([A-Z][A-Z0-9_]+)=", (ROOT / ".env.example").read_text(encoding="utf-8"), re.M))
    return {name for name in names if not name.startswith("GITHUB_")}  # provided by GitHub Actions


def documented_variables():
    text = README.read_text(encoding="utf-8")
    section = text[text.index("## Environment variables"):]
    section = section[: section.index("\n## ", 1)]
    names = set()
    for cell in re.findall(r"^\| ((?:`[A-Z][A-Z0-9_]+`(?:, )?)+) \|", section, re.M):  # one or more names per row
        names |= set(re.findall(r"`([A-Z][A-Z0-9_]+)`", cell))
    return names


def test_every_environment_variable_is_documented():
    configured, documented = configured_variables(), documented_variables()
    for expected in ("DATABASE_URL", "JWT_SECRET_KEY", "POSTGRES_PASSWORD", "TEST_POSTGRES_URL"):
        assert expected in configured, f"variable discovery missed {expected}"
    assert configured <= documented, f"undocumented variables: {sorted(configured - documented)}"
    corpus = "".join(
        p.read_text(encoding="utf-8")
        for p in [ROOT / "compose.yaml", ROOT / ".env.example", *ROOT.joinpath(".github", "workflows").glob("*.yml")]
    )
    stale = {name for name in documented - configured if name not in corpus}
    assert not stale, f"README documents variables nothing uses: {sorted(stale)}"


# --------------------------------------------------------------------------- #
# Links between README.md and docs/api.md
# --------------------------------------------------------------------------- #


def anchors(text):
    """GitHub-style heading anchors, including -1, -2 suffixes for repeated headings."""
    text = re.sub(r"^```.*?^```", "", text, flags=re.M | re.S)
    seen, result = collections.Counter(), set()
    for heading in re.findall(r"^#{1,6} (.+?)\s*$", text, re.M):
        slug = re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-")
        result.add(slug if not seen[slug] else f"{slug}-{seen[slug]}")
        seen[slug] += 1
    return result


def test_internal_links_resolve():
    texts = {"README.md": README.read_text(encoding="utf-8"), "docs/api.md": API_DOC.read_text(encoding="utf-8")}
    targets = {"README.md": anchors(texts["README.md"]), "docs/api.md": anchors(texts["docs/api.md"])}
    broken = []
    for name, text in texts.items():
        for link in re.findall(r"\]\(([^)\s]*#[^)\s]+)\)", text):
            path, anchor = link.split("#", 1)
            if path.startswith("http"):
                continue
            target = name if not path else ("docs/api.md" if path.endswith("api.md") else "README.md")
            if anchor not in targets[target]:
                broken.append(f"{name}: {link}")
    assert not broken, f"broken links: {broken}"


def test_previously_shared_readme_anchors_still_exist():
    """Links in earlier pull requests, docs/backend-status.md and the FE-04 (#22) hand-off."""
    readme = anchors(README.read_text(encoding="utf-8"))
    for anchor in ("outfit-generation", "colors", "requirements-for-the-android-app", "wardrobe-items",
                   "wardrobe-images", "saved-outfits-and-item-deletion", "run-with-docker-compose",
                   "jwt-secret-configuration", "backup-and-restore", "how-images-are-stored",
                   "migration-20261124_0003-and-data-loss"):
        assert anchor in readme, anchor


# --------------------------------------------------------------------------- #
# Release rehearsal markers (#15 phase 2)
# --------------------------------------------------------------------------- #


def test_readme_rehearsal_markers_identify_valid_procedure_blocks():
    """Every procedure the release rehearsal runs is marked exactly once, in order, on a bash block."""
    import shutil
    import subprocess
    import sys

    sys.path.insert(0, str(ROOT / "scripts" / "rehearsal"))
    import run_procedure

    text = README.read_text(encoding="utf-8")
    blocks = run_procedure.find_blocks(text)  # raises on missing, duplicate, unknown or malformed markers
    assert list(blocks) == list(run_procedure.REQUIRED_MARKERS), "markers out of README order"
    for name in run_procedure.REQUIRED_MARKERS:
        assert text.count(f"<!-- rehearsal: {name} -->") == 1, name
    assert set(run_procedure.SUBSTITUTIONS) <= set(run_procedure.REQUIRED_MARKERS)
    state = {"RELEASE_COMMIT": "0" * 40, "BASE_URL": "http://127.0.0.1:8000", "RELEASE_NAME": "20260101T000000Z",
             "RESTORE_RELEASE_NAME": "20260101T000000Z"}
    bash = shutil.which("bash")
    assert bash, "bash is needed to syntax-check the procedures"
    for name, block in blocks.items():
        rendered = run_procedure.render(name, block, state)  # raises on unresolved placeholders
        check = subprocess.run([bash, "-n"], input=rendered, capture_output=True, text=True)
        assert check.returncode == 0, f"{name}: {check.stderr}"
    # Multi-step blocks must not pass their script on standard input: `docker compose exec`/`run`
    # inside would read the rest of the script and the block would stop silently with exit 0.
    for line in re.findall(r"^\s*bash\b.*<<.*$", text, re.M):
        assert "/dev/fd/3 < /dev/null 3<<'EOF'" in line, f"block script on standard input: {line.strip()}"
    # The Restoration rehearsal section documents every substitution the rehearsal makes.
    section = text[text.index("### Restoration rehearsal"):]
    section = section[: section.index("\n## ")]
    for name, pairs in run_procedure.SUBSTITUTIONS.items():
        assert f"`{name}`" in section, f"substitution for {name} isn't documented"
        for old, _ in pairs:
            assert f"`{old}`" in section, f"substitution target {old!r} isn't documented"
