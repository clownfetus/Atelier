# Original Atelier code requires credit under GPLv3 section 7(b). See ATTRIBUTION.md.
"""Run isolated cold/warm thumbnail scheduling timings through Atelier's HTTP handlers.

This fixture simulates a slow 22 ms decoder, does not read native assets, and
reports time to four **cached** thumbnails (not browser paint time).
No GitHub actions or app data are touched. Run from the checkout with:
  python tests/thumbnail_priority_bench.py --runs 16
"""
import argparse
from collections import Counter
import math
import statistics
import time

from test_thumbnails import Thumbnails, png

CLIENT = "a" * 32


def measure(case, delay):
    picture = png()
    calls = []
    def decode(name):
        calls.append(name)
        time.sleep(delay)
        return picture

    views = [[f"Textures/Jump{view}_{index:02}" for index in range(16)] for view in range(4)]
    case.stub_native_decoder((name for view in views for name in view), decode)
    for generation, names in enumerate(views[:-1], 1):
        case.request(names, viewport=CLIENT, generation=generation)
        time.sleep(delay / 3)
    start = time.perf_counter()
    target = views[-1][:4]
    case.request(views[-1], viewport=CLIENT, generation=4)
    while time.perf_counter() - start < 8:
        if len(case.status(target)["cached"]) == len(target):
            break
        time.sleep(delay / 12)
    else:
        raise AssertionError("latest viewport did not become ready")
    cold = (time.perf_counter() - start) * 1000
    calls_at_ready = len(calls)
    for _ in range(3):
        case.request(target, viewport=CLIENT, generation=5)
    warm_start = time.perf_counter()
    for _ in range(20):
        assert case.request(target, viewport=CLIENT, generation=5)["cached"] == target
    warm = (time.perf_counter() - warm_start) * 50
    case.executor.shutdown(wait=True)
    assert not [name for name, count in Counter(calls).items() if count != 1], calls
    return cold, warm, calls_at_ready, len(calls)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=16)
    parser.add_argument("--delay-ms", type=float, default=22)
    args = parser.parse_args()
    results = []
    for _ in range(args.runs):
        case = Thumbnails()
        case.setUp()
        try:
            results.append(measure(case, args.delay_ms / 1000))
        finally:
            case.tearDown()
    cold, warm, at_ready, total = map(sorted, zip(*results))
    p95 = lambda values: values[math.ceil(len(values) * .95) - 1]
    print(f"{len(cold)} runs. Cold to first four: median {statistics.median(cold):.1f} ms, p95 {p95(cold):.1f} ms. "
          f"Warm = mean of 20 cached calls per run: median {statistics.median(warm):.2f} ms, p95 {p95(warm):.2f} ms. "
          f"Median decodes started at target ready: {statistics.median(at_ready):g}, total distinct: {statistics.median(total):g}. "
          "No duplicate decodes.")


if __name__ == "__main__":
    main()
