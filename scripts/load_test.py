"""A small load test for STAGING: how fast do the public pages answer under steady traffic? (docs/load-test.md)

    python scripts/load_test.py https://staging.example.com --users 20 --seconds 120

Each simulated visitor loads the public pages in a loop (GET only: no forms, no sign-ups, no AI calls, no payments)
and the script reports requests per second, response times (median, 95th and 99th percentile) and errors per page.
It exits non-zero if more than 1% of requests fail or the 95th percentile passes --p95-limit.

Refuses any address whose host doesn't name a test environment (a "staging", "dev", "test" or "qa" label, or
localhost), and caps visitors and duration, so it can't be pointed at production or used to flood a site.
Uses the project's existing HTTP library; no extra packages.
"""
import argparse
import statistics
import sys
import threading
import time
from collections import defaultdict
from urllib.parse import urlsplit

import httpx2 as httpx

PAGES = ["/", "/call/", "/privacy", "/terms", "/audit", "/healthz", "/readyz"]
TEST_LABELS = {"staging", "dev", "test", "qa", "localhost"}
MAX_USERS, MAX_SECONDS = 50, 600


def allowed_target(url: str) -> bool:
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.scheme not in ("https", "http") or not host:
        return False
    if parts.scheme == "http" and host not in ("localhost", "127.0.0.1"):
        return False
    labels = set(host.split(".")[:-1]) | ({host} if host in ("localhost", "127.0.0.1") else set())
    return bool(labels & TEST_LABELS) or host == "127.0.0.1"


def percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, round(pct / 100 * (len(ordered) - 1)))]


def run(base: str, users: int, seconds: float, client_factory=None) -> dict:
    base = base.rstrip("/")
    timings, errors, lock = defaultdict(list), defaultdict(int), threading.Lock()
    stop_at = time.monotonic() + seconds
    factory = client_factory or (lambda: httpx.Client(timeout=15, follow_redirects=False,
                                                      headers={"user-agent": "topnotch-load-test"}))

    def visitor(offset: int):
        with factory() as client:
            i = offset
            while time.monotonic() < stop_at:
                path = PAGES[i % len(PAGES)]
                i += 1
                start = time.perf_counter()
                try:
                    ok = client.get(base + path).status_code < 400
                except httpx.HTTPError:
                    ok = False
                elapsed = (time.perf_counter() - start) * 1000
                with lock:
                    timings[path].append(elapsed)
                    if not ok:
                        errors[path] += 1

    threads = [threading.Thread(target=visitor, args=(n,), daemon=True) for n in range(users)]
    began = time.monotonic()
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    duration = max(time.monotonic() - began, 0.001)
    every = [t for values in timings.values() for t in values]
    return {"duration": duration, "requests": len(every), "errors": sum(errors.values()),
            "rps": len(every) / duration, "p50": statistics.median(every) if every else 0.0,
            "p95": percentile(every, 95), "p99": percentile(every, 99),
            "pages": {path: {"n": len(values), "errors": errors[path], "p95": percentile(values, 95)}
                      for path, values in sorted(timings.items())}}


def main(argv=None, client_factory=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("base", help="the staging address, e.g. https://staging.example.com")
    parser.add_argument("--users", type=int, default=10, help=f"simulated visitors at once (max {MAX_USERS})")
    parser.add_argument("--seconds", type=float, default=60, help=f"how long to run (max {MAX_SECONDS})")
    parser.add_argument("--p95-limit", type=float, default=1000, help="fail if the 95th percentile passes this (ms)")
    args = parser.parse_args(argv)
    if not allowed_target(args.base):
        print("Only a test environment can be load tested: the host must have a staging, dev, test or qa label "
              "(or be localhost). Production is never load tested.")
        return 2
    if not (1 <= args.users <= MAX_USERS and 1 <= args.seconds <= MAX_SECONDS):
        print(f"Use 1 to {MAX_USERS} users and 1 to {MAX_SECONDS} seconds.")
        return 2
    result = run(args.base, args.users, args.seconds, client_factory)
    print(f"{result['requests']} requests in {result['duration']:.0f} s ({result['rps']:.1f} a second), "
          f"{result['errors']} failed")
    print(f"Response time: median {result['p50']:.0f} ms, 95% under {result['p95']:.0f} ms, "
          f"99% under {result['p99']:.0f} ms")
    for path, page in result["pages"].items():
        print(f"  {path:<10} {page['n']:>6} requests  {page['errors']:>4} failed  95% under {page['p95']:.0f} ms")
    failed_share = result["errors"] / result["requests"] if result["requests"] else 1
    if failed_share > 0.01 or result["p95"] > args.p95_limit:
        print(f"FAIL: more than 1% failed or the 95th percentile passed {args.p95_limit:.0f} ms")
        return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
