#!/usr/bin/env python3
"""Sequential latency benchmark for the release rehearsal (standard library only).

These numbers come from a GitHub-hosted runner with the API container limited by the rehearsal
(``docker update --cpus 1 --memory 2g``). They describe that environment only, are NOT production
measurements and have no pass/fail latency thresholds. Correctness failures (wrong status, wrong
result count, timeouts) are reported and fail the benchmark.

Workloads: GET /items/outfits for clean TOP x BOTTOM x SHOES wardrobes of 10x5x3 (150
combinations), 20x10x5 (1,000), 30x15x8 (3,600), 50x30x10 (15,000) and 100x50x20 (100,000), on
one dedicated benchmark account. Every workload must return exactly 10 well-formed, ranked outfits.

Method, for every workload:
- the account's wardrobe is grown through the API to the exact counts, which are then verified;
- WARMUP requests are sent and discarded;
- MEASURED requests are then sent one at a time (no concurrency) and timed with
  ``time.perf_counter`` around the whole HTTP exchange, including reading the body;
- reported: count, failures, timeouts, min, median (``statistics.median``), p95 by the
  nearest-rank method (the ceil(0.95 * n)-th smallest value; the 19th of 20) and max, in ms;
- ``docker stats`` for the API container is sampled about once a second during the workload
  (CPU % and memory: maximum and median of the samples).
"""

import argparse
import json
import math
import secrets
import socket
import statistics
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # scripts/ (smoke_test)
from smoke_test import Api, expect_status  # noqa: E402


WARMUP = 2
MEASURED = 20
REQUEST_TIMEOUT = 120
GENERATION_LIMIT = 10
# Clean TOP x BOTTOM x SHOES counts for each workload, run in this order on one dedicated
# benchmark account. Every category only grows, so items are added between workloads.
WORKLOADS = [(10, 5, 3), (20, 10, 5), (30, 15, 8), (50, 30, 10), (100, 50, 20)]
LABEL = ("Constrained GitHub-hosted runner measurement: API container limited to 1 CPU and 2 GiB "
         "(docker update), one API worker, PostgreSQL 16 in Docker on the same runner. "
         "Not a DigitalOcean production measurement.")


def nearest_rank(values, percent):
    """The nearest-rank percentile: the ceil(p/100 * n)-th smallest value (1-based)."""
    if not values:
        raise ValueError("no values")
    ordered = sorted(values)
    rank = max(1, math.ceil(percent / 100 * len(ordered)))
    return ordered[rank - 1]


def summarize(durations_ms, failures, timeouts):
    result = {"count": len(durations_ms), "failures": failures, "timeouts": timeouts}
    if durations_ms:
        result.update({
            "min_ms": round(min(durations_ms), 2),
            "median_ms": round(statistics.median(durations_ms), 2),
            "p95_ms": round(nearest_rank(durations_ms, 95), 2),
            "max_ms": round(max(durations_ms), 2),
        })
    return result


def measure(send, check, warmup=None, measured=None, clock=time.perf_counter):
    """Run ``send`` warmup + measured times; time only the measured ones.

    ``send()`` returns a response or raises (socket.timeout / TimeoutError count as timeouts);
    ``check(response)`` returns an error string or None. Failed requests aren't timed.
    """
    warmup = WARMUP if warmup is None else warmup
    measured = MEASURED if measured is None else measured
    durations, failures, timeouts, errors = [], 0, 0, []
    for index in range(warmup + measured):
        started = clock()
        try:
            response = send()
            error = check(response)
        except (socket.timeout, TimeoutError) as exc:
            error, timed_out = f"timeout: {exc}", True
        except OSError as exc:  # urllib wraps connect timeouts in URLError(reason=timeout)
            timed_out = isinstance(getattr(exc, "reason", None), (socket.timeout, TimeoutError))
            error = f"{'timeout' if timed_out else type(exc).__name__}: {exc}"
        else:
            timed_out = False
        elapsed_ms = (clock() - started) * 1000
        if index < warmup:
            if error:
                errors.append(f"warm-up: {error}")
                failures += 1
            continue
        if error:
            failures += 1
            timeouts += timed_out
            errors.append(error)
        else:
            durations.append(elapsed_ms)
    return {**summarize(durations, failures, timeouts), "errors": errors[:5]}


def expect(status, count=None):
    def check(response):
        if response.status != status:
            return f"HTTP {response.status}, expected {status}"
        if count is not None and len(response.json()) != count:
            return f"{len(response.json())} results, expected {count}"
        return None
    return check


class StatsSampler:
    """Samples ``docker stats`` for one container in the background (CPU %, memory)."""

    def __init__(self, container, interval=1.0, command=None):
        self.container, self.interval = container, interval
        self.command = command or ["docker", "stats", "--no-stream", "--format", "{{json .}}", container]
        self.samples, self._stop = [], threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def _loop(self):
        while not self._stop.is_set():
            try:
                out = subprocess.run(self.command, capture_output=True, text=True, timeout=30).stdout
                for line in out.splitlines():
                    if line.strip():
                        raw = json.loads(line)
                        self.samples.append({"cpu_percent": parse_percent(raw.get("CPUPerc")),
                                             "memory_bytes": parse_bytes(raw.get("MemUsage", "").split("/")[0])})
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
            self._stop.wait(self.interval)

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self._thread.join(timeout=60)

    def summary(self):
        cpu = [s["cpu_percent"] for s in self.samples if s["cpu_percent"] is not None]
        mem = [s["memory_bytes"] for s in self.samples if s["memory_bytes"] is not None]
        return {"samples": len(self.samples),
                "cpu_percent_max": max(cpu) if cpu else None,
                "cpu_percent_median": round(statistics.median(cpu), 2) if cpu else None,
                "memory_mib_max": round(max(mem) / 2**20, 1) if mem else None}


def parse_percent(text):
    try:
        return float(str(text).strip().rstrip("%"))
    except ValueError:
        return None


UNITS = {"b": 1, "kb": 1e3, "mb": 1e6, "gb": 1e9, "kib": 2**10, "mib": 2**20, "gib": 2**30}


def parse_bytes(text):
    text = str(text).strip().lower()
    number = text.rstrip("abcdefghijklmnopqrstuvwxyz")
    unit = text[len(number):].strip() or "b"
    try:
        return float(number) * UNITS[unit]
    except (ValueError, KeyError):
        return None


def build_user(api):
    email = f"bench-{uuid.uuid4().hex[:8]}@example.com"
    password = "Bench-" + secrets.token_urlsafe(18)
    expect_status(api.request("POST", "/auth/register",
                              json_body={"email": email, "display_name": "Benchmark", "password": password}),
                  201, "register benchmark account")
    return expect_status(api.request("POST", "/auth/login", json_body={"email": email, "password": password}),
                         200, "login benchmark account").json()["access_token"]


COLORS = ["white", "navy", "black", "khaki", "brown", "gray", "olive", "burgundy", "#AABBCC", "teal"]
PATTERNS = ["SOLID", "STRIPES", "PLAID", "SOLID", "GRAPHIC"]


def grow_wardrobe(api, token, have, want):
    """Add items so the wardrobe has exactly ``want`` (tops, bottoms, shoes); ``have`` is the current count."""
    for category, current, target in zip(("TOP", "BOTTOM", "SHOES"), have, want):
        for n in range(current, target):
            body = {"name": f"Bench {category} {n}", "category": category, "primary_color": COLORS[n % len(COLORS)],
                    "pattern": PATTERNS[n % len(PATTERNS)], "formality": 1 + n % 10, "warmth": 1 + (n * 3) % 10}
            expect_status(api.request("POST", "/items", token=token, json_body=body), 201, "create benchmark item")


def wardrobe_counts(api, token):
    items = expect_status(api.request("GET", "/items?status=CLEAN", token=token), 200, "list benchmark items").json()
    return tuple(sum(1 for i in items if i["category"] == c) for c in ("TOP", "BOTTOM", "SHOES")), len(items)


def generation_check(expected_count):
    """Status 200, exactly ``expected_count`` outfits, each one TOP/BOTTOM/SHOES, in ranking order."""
    def check(response):
        if response.status != 200:
            return f"HTTP {response.status}, expected 200"
        try:
            outfits = response.json()
        except ValueError:
            return "response is not JSON"
        if not isinstance(outfits, list) or len(outfits) != expected_count:
            return f"{len(outfits) if isinstance(outfits, list) else type(outfits).__name__} results, expected {expected_count}"
        keys = []
        for outfit in outfits:
            try:
                ids = [outfit["top_id"], outfit["bottom_id"], outfit["shoes_id"]]
                if outfit["item_ids"] != ids or [i["id"] for i in outfit["items"]] != ids:
                    return "item_ids/items don't match top_id, bottom_id, shoes_id"
                if not isinstance(outfit["score"], (int, float)):
                    return "score is not a number"
                keys.append((-outfit["score"], *ids))
            except (KeyError, TypeError):
                return "malformed outfit"
        if keys != sorted(keys):
            return "outfits are not in ranking order"
        return None
    return check


def run(api, out=print, container=None, sampler_factory=None):
    """Run every workload. Docker stats are sampled per workload when a container (or factory) is given."""
    if sampler_factory is None and container:
        sampler_factory = lambda: StatsSampler(container)  # noqa: E731
    results = {"label": LABEL, "method": __doc__.split("Method, for every workload:")[1].strip(),
               "warmup": WARMUP, "measured": MEASURED, "request_timeout_s": REQUEST_TIMEOUT, "workloads": []}
    token = build_user(api)
    have = (0, 0, 0)
    for tops, bottoms, shoes in WORKLOADS:
        grow_wardrobe(api, token, have, (tops, bottoms, shoes))
        have, total = wardrobe_counts(api, token)
        if have != (tops, bottoms, shoes) or total != tops + bottoms + shoes:
            raise ValueError(f"benchmark wardrobe is {have} ({total} clean items), expected {(tops, bottoms, shoes)}")
        combos = tops * bottoms * shoes
        expected = min(GENERATION_LIMIT, combos)
        name = f"GET /items/outfits {tops}x{bottoms}x{shoes}"
        out(f"bench {name}: {combos} combinations, {WARMUP} warm-up + {MEASURED} measured requests")
        setup = {"name": name, "clean_tops": tops, "clean_bottoms": bottoms, "clean_shoes": shoes,
                 "combinations": combos, "expected_results": expected}
        send = lambda: api.request("GET", "/items/outfits", token=token)  # noqa: E731
        if sampler_factory:
            with sampler_factory() as sampler:
                outcome = measure(send, generation_check(expected))
            outcome["docker_stats"] = sampler.summary()
        else:
            outcome = measure(send, generation_check(expected))
        results["workloads"].append({**setup, **outcome})
        out(f"bench {name}: median {outcome.get('median_ms')} ms, p95 {outcome.get('p95_ms')} ms, "
            f"min {outcome.get('min_ms')} ms, max {outcome.get('max_ms')} ms, "
            f"failures {outcome['failures']}, timeouts {outcome['timeouts']}")
    return results


def main(argv=None, out=print):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--container", help="docker container to sample with docker stats")
    parser.add_argument("--output", required=True)
    args = parser.parse_args(argv)
    api = Api(args.base_url, timeout=REQUEST_TIMEOUT)
    results = run(api, out, container=args.container)
    Path(args.output).write_text(json.dumps(results, indent=1), encoding="utf-8")
    failed = [w["name"] for w in results["workloads"] if w["failures"] or w["count"] != MEASURED]
    if failed:
        out(f"FAIL  benchmark workloads with failures: {', '.join(failed)}")
        return 1
    out(f"benchmark: {len(results['workloads'])} workloads, no failures")
    return 0


if __name__ == "__main__":
    sys.exit(main())
