#!/usr/bin/env python3
"""live_run.py — run ReconAgent live against Archil and log everything.

Two live runs back to back (the second proves audit-log persistence on
the disk), then `status` and `report`. Output is tee'd by the caller to
logs/live-run.log.

Credential routes, in order:
  1. Muse Secure Vault surrogate (custom.archil connector client) —
     the key never enters this process.
  2. ARCHIL_API_KEY environment variable (public/repo path).
"""

import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))

from agent import print_summary, run_reconciliation  # noqa: E402
from storage import ArchilRestStore  # noqa: E402


def _surrogate_api_fn():
    conn = Path.home() / "workspace/custom-connectors/custom.archil/bin"
    if not (conn / "client.py").exists():
        return None
    sys.path.insert(0, str(conn))
    import client as archil_client

    return archil_client.api


def _stamp(msg: str) -> None:
    now = datetime.now(timezone.utc).isoformat()
    print(f"[{now}] {msg}", flush=True)


def main() -> int:
    api_fn = _surrogate_api_fn()
    route = "Secure Vault surrogate (custom.archil)" if api_fn else "ARCHIL_API_KEY env"
    _stamp(f"ReconAgent LIVE run — credential route: {route}")
    store = ArchilRestStore(api_fn=api_fn)
    _stamp(f"store ready: {store.describe()}")

    data = HERE / "data"
    for i in (1, 2):
        _stamp(f"--- live run {i} of 2 ---")
        summary = run_reconciliation(store, data / "exchange.csv",
                                     data / "wallet.csv", "demo")
        print_summary(summary)
        _stamp(f"run {i} summary: matched={summary['matched']} "
               f"mismatch={summary['amount_mismatch']} "
               f"missing_in_b={summary['missing_in_b']} "
               f"missing_in_a={summary['missing_in_a']} "
               f"dup_b={summary['duplicates_in_b']} "
               f"unparseable_b={summary['unparseable_b']}")

    _stamp("--- audit log on the disk (persistence proof) ---")
    audit = store.get("audit.log").decode("utf-8")
    print(audit)
    lines = [ln for ln in audit.strip().splitlines() if ln]
    _stamp(f"audit.log lines on disk: {len(lines)}")

    _stamp("--- files on the disk ---")
    code, out, _ = store.exec("find . -type f -not -path './.archil/*' | sort")
    print(out)
    _stamp("LIVE RUN COMPLETE")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
