"""Regression tests for scripts/smoke_test.py (the production smoke test).

The script is run against the real application served by Uvicorn on a local port, so it's tested
over real HTTP exactly as an operator runs it. Negative tests change one expectation at a time and
check that the script exits non-zero and still removes the data it created.
"""

import importlib.util
import socket
import threading
import time
from pathlib import Path

import pytest
import uvicorn

from test_api import client  # noqa: F401  (migrates a temporary database and loads the app)

ROOT = Path(__file__).resolve().parents[1]
ACCOUNT_A = ("smoke-a@example.com", 'Pa"ss\\word $1 \'quoted\'')  # quotes, backslash, $ and spaces
ACCOUNT_B = ("smoke-b@example.com", "Second-Pass_123!")


def load_smoke_module():
    spec = importlib.util.spec_from_file_location("smoke_test", ROOT / "scripts" / "smoke_test.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def smoke():
    return load_smoke_module()


@pytest.fixture
def server(client):  # noqa: F811
    """The application on a free local port, for the duration of one test."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    config = uvicorn.Config(client.app, host="127.0.0.1", port=port, log_level="warning", lifespan="off")
    uvi = uvicorn.Server(config)
    thread = threading.Thread(target=uvi.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 15
    while not uvi.started:
        assert time.monotonic() < deadline, "the test server didn't start"
        time.sleep(0.02)
    yield f"http://127.0.0.1:{port}"
    uvi.should_exit = True
    thread.join(timeout=15)


@pytest.fixture
def accounts(monkeypatch, smoke, server):
    monkeypatch.setenv("FITCH_SMOKE_EMAIL", ACCOUNT_A[0])
    monkeypatch.setenv("FITCH_SMOKE_PASSWORD", ACCOUNT_A[1])
    monkeypatch.setenv("FITCH_SMOKE_EMAIL_2", ACCOUNT_B[0])
    monkeypatch.setenv("FITCH_SMOKE_PASSWORD_2", ACCOUNT_B[1])
    lines = []
    assert smoke.main(["--base-url", server, "--register"], out=lines.append, err=lines.append) == 0, lines
    return server


def account_a_data(smoke, base_url):
    api = smoke.Api(base_url)
    token = api.request("POST", "/auth/login", json_body={"email": ACCOUNT_A[0], "password": ACCOUNT_A[1]}).json()["access_token"]
    return (api.request("GET", "/items", token=token).json(), api.request("GET", "/outfits", token=token).json())


def run(smoke, base_url):
    lines = []
    code = smoke.main(["--base-url", base_url], out=lines.append, err=lines.append)
    return code, "\n".join(lines)


def test_smoke_test_passes_and_cleans_up(smoke, accounts):
    code, output = run(smoke, accounts)
    assert code == 0, output
    assert "PASS" in output and "FAIL" not in output
    assert account_a_data(smoke, accounts) == ([], [])
    # Passwords never appear in the output.
    assert ACCOUNT_A[1] not in output and ACCOUNT_B[1] not in output


def test_wrong_expected_status_fails_and_still_cleans_up(smoke, accounts, monkeypatch):
    original = smoke.expect_status

    def wrong_expectation(response, expected, what):
        if what == "download image without a token":
            expected = 200  # deliberately wrong: the API correctly returns 401
        return original(response, expected, what)

    monkeypatch.setattr(smoke, "expect_status", wrong_expectation)
    code, output = run(smoke, accounts)

    assert code == 1, output
    assert "download image without a token: expected HTTP 200, got HTTP 401" in output
    assert "PASS" not in output
    assert account_a_data(smoke, accounts) == ([], []), "cleanup must remove the created items"


def test_wrong_expected_value_fails_and_still_cleans_up(smoke, accounts, monkeypatch):
    original = smoke.expect_equal

    def wrong_expectation(actual, expected, what):
        if what == "saved outfit: item_ids":
            expected = list(reversed(expected))  # deliberately wrong order
        return original(actual, expected, what)

    monkeypatch.setattr(smoke, "expect_equal", wrong_expectation)
    code, output = run(smoke, accounts)

    assert code == 1, output
    assert "saved outfit: item_ids: expected" in output
    assert account_a_data(smoke, accounts) == ([], []), "cleanup must remove the outfit's items (and so the outfit)"


def test_cross_user_access_regression_is_detected(smoke, accounts, monkeypatch):
    """If user B could download user A's image (200), the script must fail, not just print it."""
    original = smoke.Api.request

    def leaky_request(self, method, path, token=None, json_body=None, files=None):
        response = original(self, method, path, token=token, json_body=json_body, files=files)
        if method == "GET" and "/image?v=" in path and token and response.status == 404 and smoke_state["owner"] != token:
            return smoke.Response(200, response.headers, b"fake image")
        return response

    smoke_state = {"owner": None}
    original_login = smoke.Smoke.login

    def remember_owner(self, account, label):
        token = original_login(self, account, label)
        if label == "A":
            smoke_state["owner"] = token
        return token

    monkeypatch.setattr(smoke.Smoke, "login", remember_owner)
    monkeypatch.setattr(smoke.Api, "request", leaky_request)
    code, output = run(smoke, accounts)

    assert code == 1, output
    assert "user B downloading user A's image: expected HTTP 404, got HTTP 200" in output


def simulate_cleanup_connection_failure(smoke, monkeypatch, should_fail):
    """During cleanup only, make the DELETE requests selected by should_fail(path) raise a
    connection error, as a dropped connection would. Returns the list of attempted DELETEs."""
    state = {"cleanup": False, "deletes": []}
    original_cleanup, original_request = smoke.Smoke.cleanup, smoke.Api.request

    def tracking_cleanup(self):
        state["cleanup"] = True
        return original_cleanup(self)

    def flaky_request(self, method, path, token=None, json_body=None, files=None):
        if state["cleanup"] and method == "DELETE":
            state["deletes"].append(path)
            if should_fail(path):
                raise smoke.urllib.error.URLError("simulated connection failure")
        return original_request(self, method, path, token=token, json_body=json_body, files=files)

    monkeypatch.setattr(smoke.Smoke, "cleanup", tracking_cleanup)
    monkeypatch.setattr(smoke.Api, "request", flaky_request)
    return state


def test_cleanup_request_failure_keeps_original_failure_and_continues(smoke, accounts, monkeypatch):
    """A check fails while the items and outfit exist; then the first cleanup DELETE drops its
    connection. The original failure stays visible and first, the cleanup failure is reported,
    the remaining deletions still run, and the exit code is non-zero."""
    original_equal = smoke.expect_equal

    def wrong_expectation(actual, expected, what):
        if what == "saved outfit: item_ids":
            expected = list(reversed(expected))
        return original_equal(actual, expected, what)

    monkeypatch.setattr(smoke, "expect_equal", wrong_expectation)
    first_item = {}

    def fail_first_item_delete(path):
        if path.startswith("/items/") and not first_item:
            first_item["path"] = path
            return True
        return False

    state = simulate_cleanup_connection_failure(smoke, monkeypatch, fail_first_item_delete)
    code, output = run(smoke, accounts)

    assert code == 1, output
    lines = output.splitlines()
    original = next(i for i, line in enumerate(lines) if "saved outfit: item_ids: expected" in line)
    cleanup = next(i for i, line in enumerate(lines) if f"cleanup: DELETE {first_item['path']} failed (URLError" in line)
    assert original < cleanup, "the original failure must be reported before the cleanup failure"
    assert "PASS" not in output
    assert len(state["deletes"]) == 4, f"all 3 items and the outfit must be attempted: {state['deletes']}"
    items, outfits = account_a_data(smoke, accounts)
    assert [f"/items/{item['id']}" for item in items] == [first_item["path"]], "only the failed deletion remains"
    assert outfits == [], "the outfit was still deleted after the failed item deletion"
    assert "eyJ" not in output and ACCOUNT_A[1] not in output, "no tokens or passwords in the output"


def test_cleanup_failure_after_passing_checks_prevents_pass(smoke, accounts, monkeypatch):
    state = simulate_cleanup_connection_failure(smoke, monkeypatch, lambda path: path.startswith("/outfits/"))
    code, output = run(smoke, accounts)

    assert code == 1, output
    assert "PASS" not in output
    assert "cleanup: DELETE /outfits/" in output and "failed (URLError" in output
    assert len(state["deletes"]) == 4, state["deletes"]  # 3 items (already gone: 404) and the outfit
    assert account_a_data(smoke, accounts) == ([], []), "the checks had already deleted everything"


def test_leftovers_from_an_interrupted_run_are_removed(smoke, accounts):
    api = smoke.Api(accounts)
    token = api.request("POST", "/auth/login", json_body={"email": ACCOUNT_A[0], "password": ACCOUNT_A[1]}).json()["access_token"]
    for category in ("TOP", "SHOES"):
        api.request("POST", "/items", token=token,
                    json_body={"name": f"{smoke.NAME_PREFIX} old {category}", "category": category, "primary_color": "red"})

    code, output = run(smoke, accounts)

    assert code == 0, output
    assert "removed 2 leftover smoke-test item(s)" in output
    assert account_a_data(smoke, accounts) == ([], [])


def test_unreachable_server_is_a_configuration_error(smoke, monkeypatch):
    monkeypatch.setenv("FITCH_SMOKE_EMAIL", ACCOUNT_A[0])
    monkeypatch.setenv("FITCH_SMOKE_PASSWORD", ACCOUNT_A[1])
    monkeypatch.setenv("FITCH_SMOKE_EMAIL_2", ACCOUNT_B[0])
    monkeypatch.setenv("FITCH_SMOKE_PASSWORD_2", ACCOUNT_B[1])
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]  # nothing listens here once the probe closes
    lines = []
    assert smoke.main(["--base-url", f"http://127.0.0.1:{port}"], out=lines.append, err=lines.append) == 2


def test_helpers_and_generated_image(smoke):
    ok = smoke.Response(204, {}, b"")
    assert smoke.expect_status(ok, 204, "x") is ok
    with pytest.raises(smoke.SmokeFailure, match="expected HTTP 404, got HTTP 200"):
        smoke.expect_status(smoke.Response(200, {}, b""), 404, "cross-user check")
    with pytest.raises(smoke.SmokeFailure, match="expected \\[1, 2\\], got \\[2, 1\\]"):
        smoke.expect_equal([2, 1], [1, 2], "ids")
    from PIL import Image
    import io

    image = Image.open(io.BytesIO(smoke.tiny_png()))
    image.load()
    assert image.format == "PNG" and image.size == (8, 8)
