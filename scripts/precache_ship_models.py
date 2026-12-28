#!/usr/bin/env python3
"""Politely download and cache every public ship hologram. Safe to resume."""
import argparse
import gc
import json
import os
import sys
import threading
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from modules import ship_models as sm


def valid(path, entry):
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return (
            d.get("version") == sm.VERSION
            and d.get("model") == entry["key"]
            and bool(d.get("vertices"))
            and bool(d.get("faces"))
        )
    except (OSError, ValueError, AttributeError):
        return False


def _convert_worker(blob, entry):
    data = sm.convert_glb(blob)
    if not data.get("vertices") or not data.get("faces"):
        raise ValueError("Converted model is empty")
    key = entry.get("key") or sm.normalize(entry.get("slug"))
    data.update({
        "version": sm.VERSION,
        "status": "ready",
        "source": "Fleetyards",
        "source_url": "https://fleetyards.net/ships/" + entry["slug"],
        "model": key,
        "model_name": entry["name"],
    })
    sm._atomic_json(sm._cache_path("model_" + key), data)
    return data["triangles"]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--workers", type=int, default=2, choices=(1, 2, 3))
    ap.add_argument("--delay", type=float, default=0.35,
                    help="Minimum seconds between upstream requests (default: 0.35)")
    ap.add_argument("--retries", type=int, default=3)
    ap.add_argument("--refresh", action="store_true", help="Refresh the upstream catalog first")
    ap.add_argument("--force", action="store_true", help="Redownload existing models")
    ap.add_argument("--only", nargs="*", help="Only cache these ship names")
    ap.add_argument("--threads", action="store_true",
                    help="Convert in threads instead of separate processes")
    args = ap.parse_args()

    import signal
    def stop_signal(signum, frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, stop_signal)
    signal.signal(signal.SIGINT, stop_signal)

    try:
        os.nice(10)
    except (AttributeError, OSError):
        pass

    sm.CACHE.mkdir(parents=True, exist_ok=True)
    lock_file = open(sm.CACHE / ".precache.lock", "a+")
    try:
        import fcntl
        fcntl.flock(lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except ImportError:
        pass
    except BlockingIOError:
        print("Another ship-model precache is already running.", file=sys.stderr)
        return 2

    rate_lock = threading.Lock()
    next_request = [0.0]

    def throttle():
        with rate_lock:
            now = time.monotonic()
            wait = max(0.0, next_request[0] - now)
            if wait:
                time.sleep(wait)
            next_request[0] = time.monotonic() + max(0.1, args.delay)

    def fetch(url):
        for attempt in range(args.retries + 1):
            throttle()
            try:
                return sm._fetch(url)
            except Exception as exc:
                if attempt >= args.retries:
                    raise
                if isinstance(exc, ValueError):
                    raise
                response = getattr(exc, "response", None)
                code = getattr(response, "status_code", None)
                if code is not None and 400 <= code < 500 and code not in (408, 425, 429):
                    raise
                delay = min(30.0, 2.0 ** (attempt + 1))
                if response is not None:
                    try:
                        delay = max(delay, min(120.0, float(response.headers.get("Retry-After", 0))))
                    except (TypeError, ValueError):
                        pass
                if code == 429:
                    with rate_lock:
                        next_request[0] = max(next_request[0], time.monotonic() + delay)
                print(f"Retry {attempt + 1}: {type(exc).__name__}: {str(exc)[:160]}", flush=True)
                time.sleep(delay)

    if args.refresh and hasattr(sm, "refresh_catalog"):
        ships = sm.refresh_catalog()
    else:
        ships = sm.catalog()

    if args.only:
        selected = []
        for name in args.only:
            entry, _ = sm.match_ship(name, ships)
            if entry is None:
                ap.error("Unknown ship: " + name)
            if entry not in selected:
                selected.append(entry)
        ships = selected

    started = time.time()
    results = {}
    converters = None
    if not args.threads:
        import multiprocessing
        method = "forkserver" if sys.platform.startswith("linux") else "spawn"
        converters = ProcessPoolExecutor(
            max_workers=args.workers,
            mp_context=multiprocessing.get_context(method),
            max_tasks_per_child=12,
        )

    def work(entry):
        key = entry.get("key") or sm.normalize(entry.get("slug"))
        base = {"key": key, "name": entry.get("name", "")}
        if not entry.get("holo"):
            return dict(base, status="no_upstream_holo")
        path = sm._cache_path("model_" + key)
        if not args.force and valid(path, entry):
            return dict(base, status="cached")
        t = time.time()
        try:
            blob = fetch(entry["holo"])
            if converters is not None:
                triangles = converters.submit(_convert_worker, blob, entry).result()
            else:
                triangles = _convert_worker(blob, entry)
            del blob
            gc.collect()
            return dict(base, status="downloaded", triangles=triangles,
                        seconds=round(time.time() - t, 2))
        except Exception as exc:
            return dict(base, status="failed", error=f"{type(exc).__name__}: {exc}")

    interrupted = False
    pool = ThreadPoolExecutor(max_workers=args.workers, thread_name_prefix="precache")
    futures = [pool.submit(work, entry) for entry in ships]
    try:
        for i, future in enumerate(as_completed(futures), 1):
            r = future.result()
            results[r["key"]] = r
            print(f"[{i}/{len(ships)}] {r['key']}: {r['status']}"
                  + (f" ({r['triangles']} triangles, {r['seconds']}s)" if "triangles" in r else "")
                  + (f" {r['error']}" if "error" in r else ""), flush=True)
    except KeyboardInterrupt:
        interrupted = True
        for future in futures:
            future.cancel()
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
        if converters is not None:
            converters.shutdown(wait=True, cancel_futures=True)

    counts = {}
    for r in results.values():
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    report = {
        "updated": time.time(),
        "duration_seconds": round(time.time() - started, 2),
        "total": len(ships),
        "counts": counts,
        "interrupted": interrupted,
        "results": sorted(results.values(), key=lambda r: r["key"]),
    }
    sm._atomic_json(sm.CACHE / "precache-report.json", report)
    if hasattr(sm, "write_alias_index"):
        sm.write_alias_index()
    print(json.dumps({k: v for k, v in report.items() if k != "results"}), flush=True)
    return 130 if interrupted else (1 if counts.get("failed") else 0)


if __name__ == "__main__":
    raise SystemExit(main())
