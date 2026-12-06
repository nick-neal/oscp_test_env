#!/usr/bin/env python3
"""Orchard Valley inventory sync: pushes packing-shed stock levels to the co-op API."""
import argparse
import base64
import sys
import time
import urllib.request


def main():
    parser = argparse.ArgumentParser(description="Orchard Valley inventory sync")
    parser.add_argument("--api", required=True)
    parser.add_argument("--user", required=True)
    parser.add_argument("--password", required=True)
    parser.add_argument("--interval", type=int, default=300)
    args = parser.parse_args()

    token = base64.b64encode(("%s:%s" % (args.user, args.password)).encode()).decode()
    while True:
        request = urllib.request.Request(
            args.api.rstrip("/") + "/inventory",
            headers={"Authorization": "Basic " + token},
        )
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                print("sync ok (%s)" % response.status, flush=True)
        except Exception as exc:  # the co-op API is often unreachable
            print("sync failed: %s" % exc, file=sys.stderr, flush=True)
        time.sleep(max(args.interval, 30))


if __name__ == "__main__":
    main()
