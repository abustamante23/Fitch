"""Server-side storage for wardrobe item images (issue #10).

Design rules:
- Files are named by the server: ``<uuid4 hex>.<ext>``. The client's filename is never used.
- The database stores only that name (the storage key) in ``clothing_items.image_key``.
- Files live in ``IMAGE_STORAGE_DIR``, which in Docker is a persistent named volume
  (``IMAGE_STORAGE_REQUIRE_MOUNT=true`` refuses to start if it is not mounted).
- Uploads are decoded and re-encoded before they are stored: only JPEG, PNG and WebP are
  accepted, orientation is applied, metadata (EXIF, including GPS) is removed and large
  images are downscaled.
"""
import io
import json
import logging
import os
import re
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, Optional

from fastapi import HTTPException, status
from PIL import Image, ImageOps, UnidentifiedImageError

logger = logging.getLogger(__name__)

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_STORAGE_DIR = REPO_ROOT / "data" / "images"
DEFAULT_MAX_UPLOAD_BYTES = 5 * 1024 * 1024
MAX_ALLOWED_UPLOAD_BYTES = 50 * 1024 * 1024

# Longest side of a stored image, in pixels. Larger uploads are downscaled.
MAX_STORED_DIMENSION = 2048
# Uploads whose header declares more pixels than this are rejected before decoding,
# which protects against decompression bombs (a tiny file that decodes to gigabytes).
MAX_INPUT_PIXELS = 50_000_000

# Pillow format name -> (file extension, content type).
SUPPORTED_FORMATS = {
    "JPEG": ("jpg", "image/jpeg"),
    "PNG": ("png", "image/png"),
    "WEBP": ("webp", "image/webp"),
}
CONTENT_TYPES_BY_EXTENSION = {ext: content_type for ext, content_type in SUPPORTED_FORMATS.values()}

# The only names the application ever creates. Anything else in the directory is not ours.
KEY_PATTERN = re.compile(r"^[0-9a-f]{32}\.(jpg|png|webp)$")
TEMP_PREFIX = ".upload-"
TEMP_SUFFIX = ".tmp"
TEMP_PATTERN = re.compile(r"^\.upload-[0-9a-f]{32}\.tmp$")

# Length of the key prefix used in the ``?v=`` cache-busting parameter of ``image_uri``.
VERSION_LENGTH = 8

# Literal value: Starlette renamed its HTTP_413_* constant between versions.
HTTP_413_CONTENT_TOO_LARGE = 413

_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off", ""}


class ImageConfigError(RuntimeError):
    """Raised at startup when the image storage configuration is invalid."""


@dataclass(frozen=True)
class ImageSettings:
    storage_dir: Path
    max_upload_bytes: int
    require_mount: bool


def load_image_settings(env: Mapping[str, str]) -> ImageSettings:
    raw_dir = (env.get("IMAGE_STORAGE_DIR") or "").strip()
    storage_dir = Path(raw_dir) if raw_dir else DEFAULT_STORAGE_DIR

    raw_max = (env.get("MAX_IMAGE_UPLOAD_BYTES") or str(DEFAULT_MAX_UPLOAD_BYTES)).strip()
    try:
        max_upload_bytes = int(raw_max)
    except ValueError:
        raise ImageConfigError("MAX_IMAGE_UPLOAD_BYTES must be a whole number of bytes.") from None
    if not 1 <= max_upload_bytes <= MAX_ALLOWED_UPLOAD_BYTES:
        raise ImageConfigError(f"MAX_IMAGE_UPLOAD_BYTES must be between 1 and {MAX_ALLOWED_UPLOAD_BYTES}.")

    raw_mount = (env.get("IMAGE_STORAGE_REQUIRE_MOUNT") or "").strip().lower()
    if raw_mount in _TRUE:
        require_mount = True
    elif raw_mount in _FALSE:
        require_mount = False
    else:
        raise ImageConfigError("IMAGE_STORAGE_REQUIRE_MOUNT must be true or false.")

    return ImageSettings(storage_dir=storage_dir, max_upload_bytes=max_upload_bytes, require_mount=require_mount)


def prepare_storage_dir(settings: ImageSettings) -> Path:
    """Create and check the storage directory, failing closed if it is unusable."""
    directory = settings.storage_dir
    if settings.require_mount and not os.path.ismount(directory):
        raise ImageConfigError(
            f"IMAGE_STORAGE_DIR ({directory}) is not a mounted volume, but IMAGE_STORAGE_REQUIRE_MOUNT is true. "
            "Images would be written into the container filesystem and lost when it is re-created. "
            "Mount the image_data volume there (see compose.yaml)."
        )
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ImageConfigError(f"IMAGE_STORAGE_DIR ({directory}) cannot be created: {exc.strerror}.") from None
    if not os.access(directory, os.W_OK | os.X_OK):
        raise ImageConfigError(f"IMAGE_STORAGE_DIR ({directory}) is not writable by the API process.")
    return directory.resolve()


# Validated at import time, like the JWT settings, so the API refuses to start misconfigured.
settings = load_image_settings(os.environ)
STORAGE_DIR = prepare_storage_dir(settings)
MAX_UPLOAD_BYTES = settings.max_upload_bytes


# ---------------------------------------------------------------------------
# Keys and paths
# ---------------------------------------------------------------------------


def is_valid_key(key: Optional[str]) -> bool:
    return isinstance(key, str) and KEY_PATTERN.fullmatch(key) is not None


def path_for(key: str) -> Path:
    """Return the file path for a storage key, refusing anything that is not a server key."""
    if not is_valid_key(key):
        raise ValueError("Invalid image storage key")
    path = (STORAGE_DIR / key).resolve()
    if path.parent != STORAGE_DIR:
        raise ValueError("Invalid image storage key")
    return path


def content_type_for(key: str) -> str:
    return CONTENT_TYPES_BY_EXTENSION[key.rsplit(".", 1)[1]]


def image_uri_for(item_id: int, key: Optional[str]) -> Optional[str]:
    """The public, relative image reference. Clients resolve it against the API base URL."""
    if not key:
        return None
    return f"/items/{item_id}/image?v={key[:VERSION_LENGTH]}"


# ---------------------------------------------------------------------------
# Upload validation and normalization
# ---------------------------------------------------------------------------


def _too_large() -> HTTPException:
    return HTTPException(
        status_code=HTTP_413_CONTENT_TOO_LARGE,
        detail=f"Image is too large. The maximum upload size is {MAX_UPLOAD_BYTES} bytes.",
    )


def _unsupported() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
        detail="The file is not a valid JPEG, PNG or WebP image.",
    )


def read_upload(upload) -> bytes:
    """Read an UploadFile, stopping as soon as it exceeds the size limit.

    Synchronous on purpose: endpoints that use it are plain ``def`` functions, which FastAPI
    runs in a worker thread, so the event loop is never blocked by file or image work.
    """
    chunks = []
    total = 0
    while True:
        chunk = upload.file.read(64 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > MAX_UPLOAD_BYTES:
            raise _too_large()
        chunks.append(chunk)
    if total == 0:
        raise _unsupported()
    return b"".join(chunks)


def _prepare_mode(image: Image.Image, fmt: str) -> Image.Image:
    has_alpha = image.mode in ("RGBA", "LA", "PA") or "transparency" in image.info
    if fmt != "JPEG" and "transparency" in image.info and image.mode not in ("RGBA", "LA"):
        # Palette or single-colour transparency becomes a real alpha channel, so nothing
        # depends on image.info, which is cleared before saving.
        return image.convert("RGBA")
    if fmt == "JPEG":
        return image if image.mode in ("RGB", "L") else image.convert("RGB")
    if fmt == "PNG":
        if image.mode in ("1", "L", "LA", "RGB", "RGBA"):
            return image
        return image.convert("RGBA" if has_alpha else "RGB")
    # WEBP
    if image.mode in ("RGB", "RGBA"):
        return image
    return image.convert("RGBA" if has_alpha else "RGB")


def normalize_image(data: bytes) -> tuple[bytes, str]:
    """Decode an upload and re-encode it without metadata.

    Returns ``(encoded_bytes, extension)``. The format is detected from the content,
    never from the filename or the client's Content-Type header. CPU-heavy: callers
    must not hold database locks while it runs.
    """
    allowed = list(SUPPORTED_FORMATS)
    try:
        with Image.open(io.BytesIO(data), formats=allowed) as probe:
            fmt = probe.format
            width, height = probe.size
            if width < 1 or height < 1:
                raise _unsupported()
            if width * height > MAX_INPUT_PIXELS:
                raise HTTPException(
                    status_code=HTTP_413_CONTENT_TOO_LARGE,
                    detail=f"Image dimensions are too large (maximum {MAX_INPUT_PIXELS} pixels).",
                )
            probe.verify()

        with Image.open(io.BytesIO(data), formats=allowed) as source:
            source.load()  # Fully decodes the (first frame of the) image; truncated data fails here.
            icc_profile = source.info.get("icc_profile")
            image = ImageOps.exif_transpose(source)
            image.thumbnail((MAX_STORED_DIMENSION, MAX_STORED_DIMENSION), Image.Resampling.LANCZOS)
            image = _prepare_mode(image, fmt)
            # Drop everything Pillow might copy into the output (EXIF, XMP, text chunks, comments).
            image.info = {}

            output = io.BytesIO()
            # No exif= or pnginfo= is passed, so EXIF (including GPS) and text metadata are dropped.
            # The ICC colour profile is kept so colours render correctly.
            save_options = {"icc_profile": icc_profile} if icc_profile else {}
            if fmt == "JPEG":
                image.save(output, format="JPEG", quality=85, optimize=True, **save_options)
            elif fmt == "PNG":
                image.save(output, format="PNG", optimize=True, **save_options)
            else:
                image.save(output, format="WEBP", quality=85, method=4, **save_options)
    except HTTPException:
        raise
    except Image.DecompressionBombError:
        raise HTTPException(
            status_code=HTTP_413_CONTENT_TOO_LARGE,
            detail=f"Image dimensions are too large (maximum {MAX_INPUT_PIXELS} pixels).",
        ) from None
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, EOFError, IndexError, TypeError):
        raise _unsupported() from None

    return output.getvalue(), SUPPORTED_FORMATS[fmt][0]


# ---------------------------------------------------------------------------
# File operations
# ---------------------------------------------------------------------------


def _fsync_directory(directory: Path) -> None:
    # Makes the rename durable. Not supported on Windows, where it is skipped.
    if os.name == "nt":
        return
    fd = os.open(directory, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def save_image(data: bytes, extension: str) -> str:
    """Atomically store normalized image bytes under a new random key and return the key.

    The bytes are written to a temporary file in the storage directory (never /tmp), flushed
    to disk, and renamed into place, so a crash can never leave a partially written image
    under a real key.
    """
    key = f"{uuid.uuid4().hex}.{extension}"
    final_path = path_for(key)
    temp_path = STORAGE_DIR / f"{TEMP_PREFIX}{uuid.uuid4().hex}{TEMP_SUFFIX}"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    try:
        fd = os.open(temp_path, flags, 0o640)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, final_path)
        _fsync_directory(STORAGE_DIR)
    except BaseException:
        temp_path.unlink(missing_ok=True)
        raise
    return key


def delete_image(key: Optional[str]) -> bool:
    """Best-effort removal of a stored image. Failures are logged, never raised.

    Anything left behind is found later by ``python -m backend.image_cleanup``.
    """
    if not key:
        return False
    try:
        path = path_for(key)
    except ValueError:
        logger.warning("Refusing to delete an image with an invalid storage key")
        return False
    try:
        path.unlink()
        return True
    except FileNotFoundError:
        return False
    except OSError:
        logger.exception("Could not delete image file %s; run the image cleanup command to remove it", key)
        return False


# ---------------------------------------------------------------------------
# Request size limit for uploads
# ---------------------------------------------------------------------------

UPLOAD_PATH_PATTERN = re.compile(r"^/items/[^/]+/image/?$")
# Room for the multipart boundaries and part headers around the file itself.
MULTIPART_OVERHEAD_BYTES = 64 * 1024


class UploadSizeLimitMiddleware:
    """Rejects oversized image uploads while the body is being received.

    FastAPI parses (and spools) the whole multipart body before the endpoint runs, so a limit
    checked only in the endpoint would let a client stream any amount of data first. This
    rejects a declared ``Content-Length`` over the limit immediately, and stops reading as soon
    as the received bytes pass it, without trusting the header.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "POST" or not UPLOAD_PATH_PATTERN.match(scope["path"]):
            await self.app(scope, receive, send)
            return

        limit = MAX_UPLOAD_BYTES + MULTIPART_OVERHEAD_BYTES
        declared = dict(scope.get("headers") or []).get(b"content-length")
        if declared is not None:
            try:
                too_large = int(declared) > limit
            except ValueError:
                too_large = False  # Malformed header: the server rejects it, or the byte count below applies.
            if too_large:
                await _send_json(send, HTTP_413_CONTENT_TOO_LARGE, _too_large().detail)
                return

        received = 0

        async def limited_receive():
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    # FastAPI re-raises HTTPExceptions raised while reading the body, so this
                    # becomes a normal 413 response.
                    raise _too_large()
            return message

        await self.app(scope, limited_receive, send)


async def _send_json(send, status_code: int, detail: str) -> None:
    body = json.dumps({"detail": detail}).encode("utf-8")
    await send(
        {
            "type": "http.response.start",
            "status": status_code,
            "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())],
        }
    )
    await send({"type": "http.response.body", "body": body})
