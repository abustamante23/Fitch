"""Security regression tests for JWT configuration and authentication (Issue 10, #13)."""

import base64
import json
import os
import re
import secrets
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
import pytest

from test_api import TEST_JWT_SECRET, client, login_user, register_user  # noqa: F401  (client is a fixture)

REPO_ROOT = Path(__file__).resolve().parents[1]
PLACEHOLDER_SECRET = "REPLACE_WITH_SECURE_RANDOM_SECRET"


def _load(**overrides):
    # Import lazily: backend.auth validates os.environ at import time, which the
    # `client` fixture (or the developer's environment) has already configured.
    from backend.auth import load_jwt_settings

    env = {"JWT_SECRET_KEY": secrets.token_urlsafe(48), "JWT_ALGORITHM": "HS256", "ACCESS_TOKEN_EXPIRE_MINUTES": "60"}
    env.update(overrides)
    return load_jwt_settings({k: v for k, v in env.items() if v is not None})


@pytest.fixture(autouse=True)
def _importable_auth(monkeypatch, tmp_path):
    """Make sure `backend.auth` can be imported even if no valid secret is set locally."""
    monkeypatch.setenv("JWT_SECRET_KEY", TEST_JWT_SECRET)
    monkeypatch.setenv("JWT_ALGORITHM", "HS256")
    monkeypatch.setenv("ACCESS_TOKEN_EXPIRE_MINUTES", "60")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'unused.db'}")


# --------------------------------------------------------------------------- #
# Configuration validation (unit level)
# --------------------------------------------------------------------------- #


def test_valid_secret_is_accepted():
    secret = secrets.token_urlsafe(48)
    settings = _load(JWT_SECRET_KEY=secret)
    assert settings.secret_key == secret
    assert settings.algorithm == "HS256"
    assert settings.access_token_expire_minutes == 60


def test_defaults_apply_when_optional_settings_are_unset():
    settings = _load(JWT_ALGORITHM=None, ACCESS_TOKEN_EXPIRE_MINUTES=None)
    assert settings.algorithm == "HS256"
    assert settings.access_token_expire_minutes == 60


@pytest.mark.parametrize(
    "secret",
    [
        PLACEHOLDER_SECRET,  # the old .env.example / README value (33 bytes, passed the old length check)
        "abcdefghijklmnopqrstuvwxyz123456",  # the old committed test secret
        "replace_with_secure_random_secret_please_ok",  # case variants of the placeholder
        "CHANGEME-" + secrets.token_urlsafe(32),
        "my-example-secret-" + secrets.token_urlsafe(32),
    ],
)
def test_known_placeholder_secrets_are_rejected(secret):
    from backend.auth import JWTConfigError

    with pytest.raises(JWTConfigError, match="placeholder") as excinfo:
        _load(JWT_SECRET_KEY=secret)
    assert secret not in str(excinfo.value)


@pytest.mark.parametrize("secret", [None, "", "   ", "\t\n"])
def test_missing_or_empty_secret_is_rejected(secret):
    from backend.auth import JWTConfigError

    with pytest.raises(JWTConfigError, match="not configured"):
        _load(JWT_SECRET_KEY=secret)


def test_secret_shorter_than_32_bytes_is_rejected():
    from backend.auth import JWTConfigError

    secret = secrets.token_hex(16)[:31]
    with pytest.raises(JWTConfigError, match="at least 32 bytes") as excinfo:
        _load(JWT_SECRET_KEY=secret)
    assert secret not in str(excinfo.value)


def test_secret_of_exactly_32_bytes_is_accepted():
    assert _load(JWT_SECRET_KEY=secrets.token_hex(16)).secret_key


@pytest.mark.parametrize("algorithm,min_bytes", [("HS384", 48), ("HS512", 64)])
def test_stronger_algorithms_require_longer_secrets(algorithm, min_bytes):
    from backend.auth import JWTConfigError

    with pytest.raises(JWTConfigError, match=f"at least {min_bytes} bytes"):
        _load(JWT_ALGORITHM=algorithm, JWT_SECRET_KEY=secrets.token_hex(20))
    assert _load(JWT_ALGORITHM=algorithm, JWT_SECRET_KEY=secrets.token_hex(min_bytes // 2)).algorithm == algorithm


def test_repetitive_secret_is_rejected():
    from backend.auth import JWTConfigError

    with pytest.raises(JWTConfigError, match="repetitive"):
        _load(JWT_SECRET_KEY="ab" * 32)


def test_secret_with_surrounding_whitespace_is_rejected():
    from backend.auth import JWTConfigError

    with pytest.raises(JWTConfigError, match="whitespace"):
        _load(JWT_SECRET_KEY=" " + secrets.token_urlsafe(48))


@pytest.mark.parametrize("algorithm", ["none", "None", "RS256", "ES256", "HS1"])
def test_unsupported_algorithms_are_rejected(algorithm):
    from backend.auth import JWTConfigError

    with pytest.raises(JWTConfigError, match="JWT_ALGORITHM"):
        _load(JWT_ALGORITHM=algorithm)


@pytest.mark.parametrize("value", ["0", "-5", "abc", "1.5", "100000"])
def test_invalid_token_lifetime_is_rejected(value):
    from backend.auth import JWTConfigError

    with pytest.raises(JWTConfigError, match="ACCESS_TOKEN_EXPIRE_MINUTES"):
        _load(ACCESS_TOKEN_EXPIRE_MINUTES=value)


# --------------------------------------------------------------------------- #
# Application startup (separate process, exactly like uvicorn importing the app)
# --------------------------------------------------------------------------- #


def _start_app(tmp_path, secret, algorithm="HS256"):
    env = os.environ.copy()
    env.update(
        {
            "DATABASE_URL": f"sqlite:///{tmp_path / 'startup.db'}",
            "JWT_SECRET_KEY": secret,
            "JWT_ALGORITHM": algorithm,
            "ACCESS_TOKEN_EXPIRE_MINUTES": "60",
            "IMAGE_STORAGE_DIR": str(tmp_path / "images"),
        }
    )
    env.pop("IMAGE_STORAGE_REQUIRE_MOUNT", None)
    return subprocess.run(
        [sys.executable, "-c", "import backend.main"],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_startup_succeeds_with_valid_secret(tmp_path):
    result = _start_app(tmp_path, secrets.token_urlsafe(64))
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    "secret,expected",
    [
        (PLACEHOLDER_SECRET, "placeholder"),
        ("", "not configured"),  # an empty value also stops python-dotenv from filling it in from .env
        ("short-but-not-empty-secret", "at least 32 bytes"),
    ],
)
def test_startup_fails_with_insecure_secret_without_printing_it(tmp_path, secret, expected):
    result = _start_app(tmp_path, secret)
    assert result.returncode != 0
    assert "JWTConfigError" in result.stderr
    assert expected in result.stderr
    if secret:
        assert secret not in result.stderr
        assert secret not in result.stdout


def test_startup_fails_with_none_algorithm(tmp_path):
    result = _start_app(tmp_path, secrets.token_urlsafe(64), algorithm="none")
    assert result.returncode != 0
    assert "JWT_ALGORITHM" in result.stderr


def test_env_example_does_not_ship_a_usable_secret():
    from backend.auth import JWTConfigError, load_jwt_settings

    values = {}
    for line in (REPO_ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip()

    assert "JWT_SECRET_KEY" in values, ".env.example should document JWT_SECRET_KEY"
    with pytest.raises(JWTConfigError):
        load_jwt_settings(values)


# --------------------------------------------------------------------------- #
# Token verification (API level)
# --------------------------------------------------------------------------- #


def _me(client, token):
    return client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})


def _future():
    return datetime.now(timezone.utc) + timedelta(minutes=5)


def test_valid_token_is_accepted(client):
    register_user(client, email="ok@example.com")
    assert _me(client, login_user(client, "ok@example.com", "Pass1234!")).status_code == 200


def test_token_forged_with_placeholder_secret_is_rejected(client):
    user = register_user(client, email="forge@example.com")
    forged = jwt.encode(
        {"sub": str(user["id"]), "token_type": "access", "exp": _future()}, PLACEHOLDER_SECRET, algorithm="HS256"
    )
    assert _me(client, forged).status_code == 401


def test_unsigned_alg_none_token_is_rejected(client):
    user = register_user(client, email="none@example.com")

    def b64(data):
        return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()

    payload = {"sub": str(user["id"]), "token_type": "access", "exp": int(_future().timestamp())}
    unsigned = f"{b64({'alg': 'none', 'typ': 'JWT'})}.{b64(payload)}."
    assert _me(client, unsigned).status_code == 401


def test_token_signed_with_other_hmac_algorithm_is_rejected(client):
    user = register_user(client, email="alg@example.com")
    token = jwt.encode(
        {"sub": str(user["id"]), "token_type": "access", "exp": _future()}, TEST_JWT_SECRET, algorithm="HS512"
    )
    assert _me(client, token).status_code == 401


@pytest.mark.parametrize(
    "claims",
    [
        {"token_type": "access"},  # no sub
        {"sub": "USER", "token_type": "refresh"},  # wrong token type
        {"sub": "USER"},  # no token type
        {"sub": "not-an-int", "token_type": "access"},
        {"sub": "999999", "token_type": "access"},  # user does not exist
    ],
)
def test_tokens_with_bad_claims_are_rejected(client, claims):
    user = register_user(client, email="claims@example.com")
    payload = {k: (str(user["id"]) if v == "USER" else v) for k, v in claims.items()}
    payload["exp"] = _future()
    assert _me(client, jwt.encode(payload, TEST_JWT_SECRET, algorithm="HS256")).status_code == 401


def test_token_without_expiry_is_rejected(client):
    user = register_user(client, email="noexp@example.com")
    token = jwt.encode({"sub": str(user["id"]), "token_type": "access"}, TEST_JWT_SECRET, algorithm="HS256")
    assert _me(client, token).status_code == 401


@pytest.mark.parametrize("header", ["Bearer", "Bearer ", "Basic dXNlcjpwYXNz", "garbage"])
def test_malformed_authorization_headers_are_rejected(client, header):
    assert client.get("/auth/me", headers={"Authorization": header}).status_code == 401


def test_password_hashes_never_appear_in_responses(client):
    register_response = client.post(
        "/auth/register", json={"email": "leak@example.com", "password": "Pass1234!", "display_name": "Leak"}
    )
    login_response = client.post("/auth/login", json={"email": "leak@example.com", "password": "Pass1234!"})
    token = login_response.json()["access_token"]
    me_response = _me(client, token)

    for response in (register_response, login_response, me_response):
        body = response.text
        assert "$argon2" not in body
        assert "Pass1234!" not in body
        assert "password" not in body.lower()


def test_every_protected_route_requires_authentication(client):
    """Covers routes added later automatically: anything not explicitly public must return 401.

    Routes are listed from the OpenAPI schema, which works however FastAPI nests included routers.
    """
    public = {"/health", "/auth/register", "/auth/login"}
    checked = 0
    for route_path, operations in client.app.openapi()["paths"].items():
        if route_path in public:
            continue
        path = re.sub(r"\{[^}]+\}", "1", route_path)
        for method in operations:
            response = client.request(method.upper(), path, json={})
            assert response.status_code == 401, f"{method.upper()} {route_path} returned {response.status_code}"
            checked += 1
    assert checked >= 15
