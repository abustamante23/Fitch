#!/usr/bin/env python3
"""Extract and run the README's marked operational procedures (the release rehearsal).

Each procedure block in README.md is preceded by an HTML comment ``<!-- rehearsal: NAME -->``.
This module finds exactly that block, applies only the substitutions listed in SUBSTITUTIONS for
the disposable environment, rejects any remaining ``<placeholder>``, and runs the block with
bash. The README is the source of truth: nothing else about a procedure is changed.

Block execution:
- The block is written to a script file and run as ``bash <file>`` (not ``bash -c``), so its text
  never appears in a process command line. The README's writer check uses ``pgrep -f``.
- ``set -e`` is prepended: a failing top-level command stops the block, like an operator stopping
  at the first error. The ``bash -euo pipefail <<'EOF'`` sections inside the README blocks keep
  their own strict settings.
- Requested variables (e.g. RELEASE_DIR) are recorded after a successful run, so state can be
  passed to later blocks through the environment, as in the operator's shell.
"""

import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

MARKER = re.compile(r"^(?P<indent> *)<!-- rehearsal: (?P<name>[a-z0-9-]+) -->\s*$")
# A line that starts like a marker; a mention inside text (as in the README's own description) isn't one.
ANY_MARKER = re.compile(r"^\s*<!--\s*rehearsal\b")
FENCE_OPEN = re.compile(r"^(?P<indent> *)```bash\s*$")
FENCE_CLOSE = re.compile(r"^ *```\s*$")
# Documentation placeholders such as <full-approved-commit-sha>, <RELEASE> or <user>. Shell syntax
# never matches: heredocs (<<'EOF', <<STATE), redirections (< "$file") and process substitution.
PLACEHOLDER = re.compile(r"<[A-Za-z][A-Za-z0-9_.-]*(?: [A-Za-z0-9_.-]+)*>")

# Every procedure the rehearsal runs, in README order. test_docs.py enforces this list.
REQUIRED_MARKERS = (
    "procedures-setup",
    "release-keep-image",
    "release-build",
    "release-migrate",
    "release-verify-db",
    "release-start",
    "release-health",
    "release-end-maintenance",
    "failed-migration-table-sizes",
    "rollback",
    "identify",
    "stop-writers-pause",
    "stop-writers-check",
    "backup-resume",
    "coordinated-backup",
    "verify-backup",
    "offsite-copy",
    "restore-prepare",
    "restore-db",
    "restore-stage-images",
    "restore-replace-images",
    "restore-check-standalone",
    "restore-start",
)

# The only text changes made to a procedure for the disposable environment (documented in README
# "Restoration rehearsal"). Each (old, new) pair must match the block at least once; "{NAME}"
# in a replacement is filled from the rehearsal state and must be known.
SUBSTITUTIONS = {
    # The release commit chosen in step 1 (a full SHA).
    "release-build": [("<full-approved-commit-sha>", "{RELEASE_COMMIT}")],
    # The public HTTPS URL becomes the local API (no Caddy, no TLS in the rehearsal).
    "release-health": [("https://api.fitch.live", "{BASE_URL}")],
    # Off-Droplet transfer becomes a local copy into the rehearsal's work directory.
    "offsite-copy": [
        ("scp -r <user>@<droplet>:fitch-releases/<RELEASE>/backup", "cp -r ~/fitch-releases/<RELEASE>/backup"),
        ("<RELEASE>", "{RELEASE_NAME}"),
    ],
    # The backup set to restore: a release directory name under ~/fitch-releases.
    "restore-prepare": [("<RELEASE>", "{RESTORE_RELEASE_NAME}")],
}


class ProcedureError(Exception):
    """The README doesn't contain a valid, uniquely marked procedure block."""


@dataclass
class Result:
    name: str
    returncode: int
    output: str
    seconds: float
    state: dict = field(default_factory=dict)

    @property
    def ok(self):
        return self.returncode == 0


def find_blocks(text, required=REQUIRED_MARKERS):
    """Return {marker: block text} for every marker; validate the whole document."""
    lines = text.replace("\r\n", "\n").split("\n")
    found = {}
    for index, line in enumerate(lines):
        if not ANY_MARKER.search(line):
            continue
        match = MARKER.match(line)
        if not match:
            raise ProcedureError(f"line {index + 1}: malformed rehearsal marker: {line.strip()!r}")
        name = match.group("name")
        if name not in required:
            raise ProcedureError(f"line {index + 1}: unknown rehearsal marker {name!r}")
        if name in found:
            raise ProcedureError(f"line {index + 1}: duplicate rehearsal marker {name!r}")
        if index + 1 >= len(lines) or not FENCE_OPEN.match(lines[index + 1]):
            raise ProcedureError(f"marker {name!r} (line {index + 1}) isn't followed by a ```bash block")
        indent = len(FENCE_OPEN.match(lines[index + 1]).group("indent"))
        body = []
        for j in range(index + 2, len(lines)):
            if FENCE_CLOSE.match(lines[j]):
                break
            body.append(lines[j][indent:] if lines[j].startswith(" " * indent) else lines[j])
        else:
            raise ProcedureError(f"marker {name!r}: the ```bash block is never closed")
        if not any(line.strip() for line in body):
            raise ProcedureError(f"marker {name!r}: the block is empty")
        found[name] = "\n".join(body) + "\n"
    missing = [name for name in required if name not in found]
    if missing:
        raise ProcedureError(f"missing rehearsal markers: {', '.join(missing)}")
    return found


def render(name, block, state):
    """Apply the allowlisted substitutions for this block; reject anything left unresolved."""
    for old, new in SUBSTITUTIONS.get(name, []):
        if old not in block:
            raise ProcedureError(f"{name}: substitution target not found (README changed?): {old!r}")
        for key in re.findall(r"\{([A-Z_]+)\}", new):
            if not state.get(key):
                raise ProcedureError(f"{name}: no value for {{{key}}}")
            new = new.replace("{" + key + "}", str(state[key]))
        block = block.replace(old, new)
    left = sorted(set(PLACEHOLDER.findall(block)))
    if left:
        raise ProcedureError(f"{name}: unresolved placeholders: {', '.join(left)}")
    return block


def sanitize(text, secrets=()):
    """Mask known secret values, bearer tokens and JWTs in output that may be stored."""
    for value in sorted((s for s in secrets if s and len(s) >= 6), key=len, reverse=True):
        text = text.replace(value, "***")
    text = re.sub(r"(?i)(authorization:\s*bearer\s+)\S+", r"\1***", text)
    return re.sub(r"eyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{8,}", "***JWT***", text)


def run(name, readme_text, env, state, capture=(), timeout=1800, secrets=(), cwd=None, required=REQUIRED_MARKERS):
    """Render and run one procedure. Returns a Result with sanitized output and captured state."""
    script = render(name, find_blocks(readme_text, required)[name], state)
    with tempfile.TemporaryDirectory(prefix="procedure-") as work:
        state_file = Path(work, "state")
        body = "set -e\n" + script
        if capture:
            body += "".join(f'printf "%s=%s\\n" {var} "${{{var}:-}}" >> {quote(state_file)}\n' for var in capture)
        script_file = Path(work, f"{name}.sh")
        script_file.write_text(body, encoding="utf-8", newline="\n")
        started = time.monotonic()
        try:
            completed = subprocess.run(
                [bash_executable(env), str(script_file)], cwd=cwd, env=env, capture_output=True, text=True,
                timeout=timeout, stdin=subprocess.DEVNULL,
            )
            code, output = completed.returncode, completed.stdout + completed.stderr
        except subprocess.TimeoutExpired as exc:
            code = 124
            output = (exc.stdout or "") + (exc.stderr or "") + f"\nTIMEOUT after {timeout} s"
            output = output if isinstance(output, str) else output.decode("utf-8", "replace")
        captured = {}
        if code == 0 and state_file.exists():
            for line in state_file.read_text(encoding="utf-8").splitlines():
                key, _, value = line.partition("=")
                captured[key] = value
    return Result(name, code, sanitize(output, secrets), time.monotonic() - started, captured)


def bash_executable(env):
    """bash from the PATH (on Windows a bare \"bash\" can start the WSL launcher instead of Git Bash)."""
    return shutil.which("bash", path=(env or {}).get("PATH")) or shutil.which("bash") or "bash"


def quote(path):
    return "'" + str(path).replace("'", "'\\''") + "'"


if __name__ == "__main__":  # validate a README: python run_procedure.py README.md
    import sys

    blocks = find_blocks(Path(sys.argv[1] if len(sys.argv) > 1 else "README.md").read_text(encoding="utf-8"))
    print(f"{len(blocks)} procedures found: {', '.join(blocks)}")
