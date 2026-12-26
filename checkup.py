#!/usr/bin/env python3
"""
Mongrel Hub — functionality checkup
Run this later (when the user asks) to verify the installed instance is healthy.
Does not require the game to be running.

Usage:
    python checkup.py                  # checks local http://127.0.0.1:8000
    python checkup.py --url http://192.168.1.10:8000
"""

import argparse
import json
import sys
from urllib.request import urlopen, Request
from urllib.error import URLError, HTTPError

DEFAULT_URL = "http://127.0.0.1:8000"


def check(url: str, path: str, expect_keys=None):
    full = url.rstrip("/") + path
    try:
        req = Request(full, headers={"Accept": "application/json"})
        with urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode())
            ok = True
            missing = []
            if expect_keys:
                for k in expect_keys:
                    if k not in data:
                        missing.append(k)
                ok = not missing
            return {
                "path": path,
                "status": resp.status,
                "ok": ok,
                "missing": missing,
                "snippet": {k: data.get(k) for k in (expect_keys or list(data)[:4])}
            }
    except Exception as e:
        return {"path": path, "ok": False, "error": str(e)}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--url", default=DEFAULT_URL)
    args = p.parse_args()
    url = args.url.rstrip("/")

    checks = [
        ("/api/status", ["app", "version", "modules"]),
        ("/api/telemetry/latest", ["status"]),
        ("/api/systems", ["list"]),
        ("/api/live-map/live", ["members", "snares", "source"]),
        ("/api/mining/hold", ["hold"]),
        ("/api/fleet/org", ["fleet"]),
        ("/api/config/", ["member_id"]),
    ]

    print(f"Mongrel Hub checkup — {url}")
    print("-" * 50)
    all_ok = True
    for path, keys in checks:
        r = check(url, path, keys)
        status = "OK" if r.get("ok") else "FAIL"
        if not r.get("ok"):
            all_ok = False
        print(f"{status:4} {path}")
        if r.get("error"):
            print(f"     {r['error']}")
        elif r.get("missing"):
            print(f"     missing keys: {r['missing']}")
        else:
            print(f"     {r.get('snippet')}")

    print("-" * 50)
    print("ALL OK" if all_ok else "SOME CHECKS FAILED")
    sys.exit(0 if all_ok else 1)


if __name__ == "__main__":
    main()
