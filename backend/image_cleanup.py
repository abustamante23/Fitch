"""Find and remove image files and references that are out of sync (issue #10).

Usage:
    python -m backend.image_cleanup [--delete] [--clear-missing] [--min-age-minutes 60]

In production:
    docker compose run --rm api python -m backend.image_cleanup            # dry run
    docker compose run --rm api python -m backend.image_cleanup --delete   # remove orphans

What it reports:
- orphaned files:  correctly named image files that no clothing item references
                   (left behind if the process stopped between a commit and a file delete)
- stale temp files: ``.upload-*.tmp`` files left by an interrupted upload
- missing files:    items whose ``image_key`` points to a file that does not exist
- unrecognized:     anything else in the directory; reported only, never deleted

Safety:
- Dry run by default. ``--delete`` removes orphaned and stale temp files; ``--clear-missing``
  clears ``image_key`` on items whose file is missing.
- Files modified within ``--min-age-minutes`` are skipped, so an upload that has written its
  file but not yet committed is never removed.
- Each orphan is re-checked against the database immediately before it is deleted.
- Symlinks are never followed, and only names the application itself creates are deleted.

Exit codes: 0 nothing left to fix, 1 problems found (dry run, or not all fixed), 2 error.
"""
import argparse
import os
import sys
import time
from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

from sqlalchemy import select, update

try:
    from . import images
    from .db import SessionLocal
    from .models import ClothingItem
except Exception as _import_error:  # e.g. ImageConfigError: report it with the documented exit code.
    if __name__ == "__main__":
        print(f"Image cleanup failed: {_import_error}", file=sys.stderr)
        sys.exit(2)
    raise

EXIT_CLEAN = 0
EXIT_PROBLEMS = 1
EXIT_ERROR = 2
DEFAULT_MIN_AGE_MINUTES = 60


@dataclass
class CleanupReport:
    orphaned: List[str] = field(default_factory=list)
    stale_temp: List[str] = field(default_factory=list)
    recent: List[str] = field(default_factory=list)
    unrecognized: List[str] = field(default_factory=list)
    missing: List[Tuple[int, str]] = field(default_factory=list)
    deleted: List[str] = field(default_factory=list)
    cleared: List[Tuple[int, str]] = field(default_factory=list)
    skipped: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)

    def unresolved(self) -> int:
        """Problems still present after any requested actions."""
        fixed = set(self.deleted)
        cleared = set(self.cleared)
        remaining_files = [name for name in self.orphaned + self.stale_temp if name not in fixed]
        remaining_missing = [entry for entry in self.missing if entry not in cleared]
        return len(remaining_files) + len(remaining_missing) + len(self.errors)


def _referenced_keys(db) -> set:
    return set(db.execute(select(ClothingItem.image_key).where(ClothingItem.image_key.isnot(None))).scalars())


def _is_referenced(db, key: str) -> bool:
    return db.execute(select(ClothingItem.id).where(ClothingItem.image_key == key).limit(1)).first() is not None


def scan(db, min_age_seconds: float, now: Optional[float] = None) -> CleanupReport:
    now = time.time() if now is None else now
    report = CleanupReport()
    referenced = _referenced_keys(db)
    db.rollback()

    with os.scandir(images.STORAGE_DIR) as entries:
        for entry in sorted(entries, key=lambda e: e.name):
            name = entry.name
            if entry.is_symlink() or not entry.is_file(follow_symlinks=False):
                report.unrecognized.append(name)
                continue
            is_key = images.is_valid_key(name)
            is_temp = images.TEMP_PATTERN.fullmatch(name) is not None
            if not (is_key or is_temp):
                report.unrecognized.append(name)
                continue
            if is_key and name in referenced:
                continue
            age = now - entry.stat(follow_symlinks=False).st_mtime
            if age < min_age_seconds:
                report.recent.append(name)
            elif is_key:
                report.orphaned.append(name)
            else:
                report.stale_temp.append(name)

    rows = db.execute(
        select(ClothingItem.id, ClothingItem.image_key).where(ClothingItem.image_key.isnot(None)).order_by(ClothingItem.id)
    ).all()
    db.rollback()
    for item_id, key in rows:
        if not images.is_valid_key(key) or not images.path_for(key).is_file():
            report.missing.append((item_id, key))

    return report


def delete_files(db, report: CleanupReport, min_age_seconds: float) -> None:
    for name in report.orphaned + report.stale_temp:
        path = images.STORAGE_DIR / name
        try:
            stat = os.stat(path, follow_symlinks=False)
            if time.time() - stat.st_mtime < min_age_seconds:
                report.skipped.append(name)  # Modified since the scan.
                continue
            if images.is_valid_key(name) and _is_referenced(db, name):
                report.skipped.append(name)  # Became referenced since the scan.
                continue
            path.unlink()
            report.deleted.append(name)
        except FileNotFoundError:
            report.deleted.append(name)  # Already gone, which is the goal.
        except OSError as exc:
            report.errors.append(f"could not delete {name}: {exc.strerror}")
        finally:
            db.rollback()


def clear_missing(db, report: CleanupReport) -> None:
    for item_id, key in report.missing:
        try:
            if images.is_valid_key(key) and images.path_for(key).is_file():
                report.skipped.append(key)  # The file exists again.
                continue
            # Compare-and-swap: only clear the key if it has not been replaced since the scan.
            result = db.execute(
                update(ClothingItem)
                .where(ClothingItem.id == item_id, ClothingItem.image_key == key)
                .values(image_key=None)
                .execution_options(synchronize_session=False)
            )
            db.commit()
            if result.rowcount == 1:
                report.cleared.append((item_id, key))
            else:
                report.skipped.append(key)
        except Exception as exc:
            db.rollback()
            report.errors.append(f"could not clear the image of item {item_id}: {exc}")


def print_report(report: CleanupReport, delete: bool, clear: bool, out=sys.stdout) -> None:
    def section(title, values):
        if values:
            print(f"{title} ({len(values)}):", file=out)
            for value in values:
                print(f"  {value}", file=out)

    print(f"Image storage: {images.STORAGE_DIR}", file=out)
    section("Orphaned files (no item references them)", report.orphaned)
    section("Stale temporary upload files", report.stale_temp)
    section(
        "Items whose image file is missing",
        [f"item {item_id}: {key}" for item_id, key in report.missing],
    )
    section("Recent files skipped (inside the grace period)", report.recent)
    section("Unrecognized entries (never deleted; check manually)", report.unrecognized)
    section("Deleted", report.deleted)
    section("Cleared image references", [f"item {item_id}: {key}" for item_id, key in report.cleared])
    section("Skipped because they changed during cleanup", report.skipped)
    section("Errors", report.errors)

    if not delete and (report.orphaned or report.stale_temp):
        print("Dry run: nothing was deleted. Re-run with --delete to remove the files above.", file=out)
    if not clear and report.missing:
        print("Re-run with --clear-missing to clear references to missing files.", file=out)
    remaining = report.unresolved()
    print("Result: nothing to fix." if remaining == 0 else f"Result: {remaining} problem(s) remaining.", file=out)


def run(delete: bool, clear: bool, min_age_minutes: float, out=sys.stdout) -> int:
    db = SessionLocal()
    try:
        min_age_seconds = min_age_minutes * 60
        report = scan(db, min_age_seconds)
        if delete:
            delete_files(db, report, min_age_seconds)
        if clear:
            clear_missing(db, report)
        print_report(report, delete, clear, out=out)
        return EXIT_PROBLEMS if report.unresolved() else EXIT_CLEAN
    finally:
        db.close()


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m backend.image_cleanup",
        description="Report (and optionally fix) image files and references that are out of sync.",
    )
    parser.add_argument("--delete", action="store_true", help="delete orphaned and stale temporary files")
    parser.add_argument(
        "--clear-missing", action="store_true", help="clear image references whose file is missing"
    )
    parser.add_argument(
        "--min-age-minutes",
        type=float,
        default=DEFAULT_MIN_AGE_MINUTES,
        help=f"skip files modified more recently than this (default {DEFAULT_MIN_AGE_MINUTES})",
    )
    args = parser.parse_args(argv)
    if args.min_age_minutes < 0:
        parser.error("--min-age-minutes must not be negative")
    return args


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    try:
        return run(args.delete, args.clear_missing, args.min_age_minutes)
    except Exception as exc:  # Report, don't crash with a traceback, and signal failure to cron.
        print(f"Image cleanup failed: {exc}", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    sys.exit(main())
