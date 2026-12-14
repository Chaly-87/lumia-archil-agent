#!/usr/bin/env python3
"""agent.py — ReconAgent: a ledger-reconciliation agent on Archil.

The agent keeps its working data on an Archil disk:
  raw/<run>/a.csv, raw/<run>/b.csv   the two exports under reconciliation
  bin/reconcile.py                   the reconciliation program (self-uploaded)
  runs/<run>/summary.json            machine-readable result
  runs/<run>/report.md               human-readable report
  audit.log                          append-only log of every run

Each run: upload inputs -> execute reconcile.py next to the data
(Archil serverless exec in live mode) -> fetch the report -> append to
the audit log. Because everything lives on the disk, the next run (or a
different agent instance) sees the full history.

Usage:
  python3 agent.py demo                 # sample data, end to end
  python3 agent.py run --a A.csv --b B.csv --label december
  python3 agent.py status               # show the audit log tail
  python3 agent.py report               # print the latest report

Live mode needs ARCHIL_API_KEY (and optionally ARCHIL_REGION).
Without a key the agent runs in dry-run mode against ./.local-disk,
which mimics the disk + exec contract locally.
"""

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from storage import get_store  # noqa: E402

HERE = Path(__file__).parent


def _ts() -> str:
    now = datetime.now(timezone.utc)
    return now.strftime("%Y%m%dT%H%M%S") + f"{now.microsecond // 1000:03d}Z"


def _step(msg: str) -> None:
    print(f"  -> {msg}", flush=True)


def run_reconciliation(store, a_path: Path, b_path: Path, label: str) -> dict:
    run_id = f"{label}-{_ts()}"
    print(f"ReconAgent run '{run_id}' on {store.describe()}")

    _step("uploading inputs to the disk")
    store.put(f"raw/{run_id}/a.csv", a_path.read_bytes())
    store.put(f"raw/{run_id}/b.csv", b_path.read_bytes())

    _step("uploading reconcile.py to the disk")
    store.put("bin/reconcile.py", (HERE / "reconcile.py").read_bytes())

    _step("executing reconciliation next to the data (exec)")
    cmd = (f"python3 bin/reconcile.py --a raw/{run_id}/a.csv "
           f"--b raw/{run_id}/b.csv --out-dir runs/{run_id} --label {run_id}")
    exit_code, stdout, stderr = store.exec(cmd)
    if exit_code != 0:
        print(f"exec failed (exit {exit_code}):\n{stderr}", file=sys.stderr)
        raise SystemExit(1)
    print(stdout.strip())

    _step("fetching report from the disk")
    summary = json.loads(store.get(f"runs/{run_id}/summary.json").decode("utf-8"))

    _step("appending to the audit log on the disk")
    audit_line = (
        f"{datetime.now(timezone.utc).isoformat()} run={run_id} "
        f"matched={summary['matched']} mismatches={summary['amount_mismatch']} "
        f"missing_in_b={summary['missing_in_b']} missing_in_a={summary['missing_in_a']} "
        f"dup_b={len(summary['duplicates_in_b'])} store={store.describe()}\n"
    )
    store.append("audit.log", audit_line)
    summary["run_id"] = run_id
    return summary


def print_summary(summary: dict) -> None:
    print()
    print(f"  matched:            {summary['matched']}")
    print(f"  amount mismatches:  {summary['amount_mismatch']}")
    print(f"  missing in B:       {summary['missing_in_b']}")
    print(f"  missing in A:       {summary['missing_in_a']}")
    print(f"  duplicate ids in B: {summary['duplicates_in_b']}")
    print(f"  unparseable in B:   {summary['unparseable_b']}")
    print(f"  report:             runs/{summary['run_id']}/report.md (on the disk)")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="ReconAgent — ledger reconciliation on Archil")
    parser.add_argument("--dry-run", action="store_true",
                        help="force local dry-run backend (.local-disk)")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("demo", help="run the bundled sample-data demo end to end")

    p_run = sub.add_parser("run", help="reconcile two CSV exports")
    p_run.add_argument("--a", required=True, help="CSV export A (e.g. exchange)")
    p_run.add_argument("--b", required=True, help="CSV export B (e.g. wallet)")
    p_run.add_argument("--label", default="run", help="label for this run")

    sub.add_parser("status", help="show the audit log tail from the disk")
    sub.add_parser("report", help="print the latest report from the disk")

    args = parser.parse_args(argv)
    store = get_store(dry_run=args.dry_run,
                      local_root=str(HERE / ".local-disk"))

    if args.command == "demo":
        data = HERE / "data"
        if not (data / "exchange.csv").exists():
            _step("generating sample data")
            import make_sample_data
            make_sample_data.main()
        summary = run_reconciliation(store, data / "exchange.csv",
                                     data / "wallet.csv", "demo")
        print_summary(summary)
    elif args.command == "run":
        summary = run_reconciliation(store, Path(args.a), Path(args.b), args.label)
        print_summary(summary)
    elif args.command == "status":
        if store.exists("audit.log"):
            lines = store.get("audit.log").decode("utf-8").strip().splitlines()
            print(f"audit log on {store.describe()} — last {min(10, len(lines))} runs:")
            for line in lines[-10:]:
                print(" ", line)
        else:
            print("no runs yet on this disk")
    elif args.command == "report":
        if store.exists("audit.log"):
            last = store.get("audit.log").decode("utf-8").strip().splitlines()[-1]
            run_id = last.split("run=")[1].split()[0]
            print(store.get(f"runs/{run_id}/report.md").decode("utf-8"))
        else:
            print("no reports yet on this disk")
    return 0


if __name__ == "__main__":
    sys.exit(main())
