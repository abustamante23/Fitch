import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Mapping, Optional

import jwt
from argon2 import PasswordHasher
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from .db import SessionLocal
from .models import User


class JWTConfigError(RuntimeError):
    """Raised at startup when the JWT configuration is missing or insecure.

    Messages never include the configured secret value.
    """


# Only HMAC algorithms are supported: the app signs and verifies with one shared
# secret. Anything else (notably "none") must never be accepted from the environment.
# Minimum key sizes follow RFC 7518 section 3.2: the key must be at least as long as the hash.
ALLOWED_JWT_ALGORITHMS = {"HS256": 32, "HS384": 48, "HS512": 64}

# Placeholder or example values that have appeared in this repository's docs, examples
# or tests. A key that is public is not a secret.
KNOWN_INSECURE_SECRETS = frozenset(
    {
        "REPLACE_WITH_SECURE_RANDOM_SECRET",
        "abcdefghijklmnopqrstuvwxyz123456",
    }
)
# Case-insensitive substrings that mark an unedited template value.
INSECURE_SECRET_MARKERS = ("REPLACE_WITH", "REPLACE_ME", "CHANGE_ME", "CHANGEME", "YOUR_SECRET", "EXAMPLE")
MIN_DISTINCT_SECRET_CHARS = 10
MAX_ACCESS_TOKEN_EXPIRE_MINUTES = 60 * 24 * 7

SECRET_GENERATION_HINT = (
    'Generate one with: python -c "import secrets; print(secrets.token_urlsafe(64))" '
    "and set it in the environment (or in a .env file that is never committed)."
)


@dataclass(frozen=True)
class JWTSettings:
    secret_key: str
    algorithm: str
    access_token_expire_minutes: int


def load_jwt_settings(env: Mapping[str, str]) -> JWTSettings:
    """Validate the JWT configuration in ``env``, failing closed on anything insecure."""
    algorithm = (env.get("JWT_ALGORITHM") or "HS256").strip().upper()
    if algorithm not in ALLOWED_JWT_ALGORITHMS:
        raise JWTConfigError(
            f"JWT_ALGORITHM must be one of {', '.join(sorted(ALLOWED_JWT_ALGORITHMS))}; "
            "other algorithms (including 'none') are not supported."
        )

    secret = env.get("JWT_SECRET_KEY")
    if secret is None or not secret.strip():
        raise JWTConfigError(f"JWT_SECRET_KEY is not configured. {SECRET_GENERATION_HINT}")
    if secret != secret.strip():
        raise JWTConfigError("JWT_SECRET_KEY must not have leading or trailing whitespace.")

    upper = secret.upper()
    if secret in KNOWN_INSECURE_SECRETS or any(marker in upper for marker in INSECURE_SECRET_MARKERS):
        raise JWTConfigError(
            "JWT_SECRET_KEY is set to a publicly known placeholder or example value, "
            f"so anyone could forge tokens with it. {SECRET_GENERATION_HINT}"
        )

    min_bytes = ALLOWED_JWT_ALGORITHMS[algorithm]
    if len(secret.encode("utf-8")) < min_bytes:
        raise JWTConfigError(
            f"JWT_SECRET_KEY must be at least {min_bytes} bytes long for {algorithm} signing. {SECRET_GENERATION_HINT}"
        )
    if len(set(secret)) < MIN_DISTINCT_SECRET_CHARS:
        raise JWTConfigError(f"JWT_SECRET_KEY is too repetitive to be a random secret. {SECRET_GENERATION_HINT}")

    raw_expiry = (env.get("ACCESS_TOKEN_EXPIRE_MINUTES") or "60").strip()
    try:
        expire_minutes = int(raw_expiry)
    except ValueError:
        raise JWTConfigError("ACCESS_TOKEN_EXPIRE_MINUTES must be a whole number of minutes.") from None
    if not 1 <= expire_minutes <= MAX_ACCESS_TOKEN_EXPIRE_MINUTES:
        raise JWTConfigError(
            f"ACCESS_TOKEN_EXPIRE_MINUTES must be between 1 and {MAX_ACCESS_TOKEN_EXPIRE_MINUTES} (7 days)."
        )

    return JWTSettings(secret_key=secret, algorithm=algorithm, access_token_expire_minutes=expire_minutes)


# Validated at import time, so the application refuses to start with an insecure configuration.
_settings = load_jwt_settings(os.environ)
JWT_SECRET_KEY = _settings.secret_key
JWT_ALGORITHM = _settings.algorithm
ACCESS_TOKEN_EXPIRE_MINUTES = _settings.access_token_expire_minutes
password_hasher = PasswordHasher()
security = HTTPBearer(auto_error=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def hash_password(password: str) -> str:
    return password_hasher.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return password_hasher.verify(password_hash, password)
    except Exception:
        return False


def create_access_token(user_id: int) -> str:
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    payload = {
        "sub": str(user_id),
        "token_type": "access",
        "exp": expires_at,
    }
    return jwt.encode(payload, JWT_SECRET_KEY, algorithm=JWT_ALGORITHM)


def get_user_id_from_token(token: str) -> int:
    try:
        payload = jwt.decode(
            token,
            JWT_SECRET_KEY,
            algorithms=[JWT_ALGORITHM],
            options={"require": ["exp", "sub", "token_type"]},
        )
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid authentication credentials") from exc

    if payload.get("token_type") != "access":
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid authentication credentials")

    try:
        return int(payload["sub"])
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid authentication credentials") from exc


def get_current_user(
    db: Session = Depends(get_db),
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
) -> User:
    if not credentials or not credentials.credentials:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not authenticated")

    user_id = get_user_id_from_token(credentials.credentials)
    user = db.query(User).filter(User.id == user_id).first()
    if not user:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid authentication credentials")

    return user
