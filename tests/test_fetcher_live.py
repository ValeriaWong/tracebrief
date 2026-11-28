#!/usr/bin/env python3
"""Live fetcher smoke test (manual, network-dependent, NOT a gate).

Run from the repo root:

    python3 tests/test_fetcher_live.py

Makes one real arXiv API call and one real Semantic Scholar call for the
same known paper (1706.03762) and prints what came back. If the network
is unavailable the test reports that honestly and exits 2; it never
fails the B1 checkpoint, which is the mock smoke test.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))), "src"))

from tracebrief.fetcher import fetch_source  # noqa: E402


def main():
    source = {"source_id": "paper-01", "ref": "arXiv:1706.03762",
              "kind": "paper"}
    try:
        content, receipt = fetch_source(source, mock=False)
    except Exception as exc:  # network or API unavailable
        print("LIVE FETCHER UNAVAILABLE: %s" % exc)
        return 2
    print("receipt:", receipt)
    if content is None:
        print("LIVE FETCHER FAILED: %s" % receipt.get("error"))
        return 1
    print("title:", content.get("title"))
    print("authors:", (content.get("authors") or [])[:3])
    print("year:", content.get("year"))
    print("abstract chars:", len(content.get("text", "")))
    print("url:", content.get("url"))
    ok = (content.get("title") or "").startswith("Attention Is All You Need")
    print("LIVE FETCHER OK" if ok else "LIVE FETCHER MISMATCH: title wrong")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
