#!/usr/bin/env python3
"""capture_session.py — record a real live ReconAgent session for the demo video.

Runs the exact commands shown in the video against the live Archil disk
and saves each segment's output with wall-clock timings to
video/session.json. The video renderer replays this real output.
"""

import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).parent.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(Path.home() / "workspace/custom-connectors/custom.archil/bin"))

import client as archil_client  # noqa: E402
from agent import run_reconciliation  # noqa: E402
from storage import ArchilRestStore  # noqa: E402

segments = []


def seg(title, fn):
    t0 = time.time()
    lines = fn()
    dt = time.time() - t0
    segments.append({"title": title, "lines": lines, "seconds": round(dt, 2)})
    print(f"[capture] {title}: {dt:.1f}s, {len(lines)} lines", flush=True)
    return lines


def main():
    store = ArchilRestStore(api_fn=archil_client.api)
    data = HERE / "data"

    def heads():
        out = ["$ head -6 data/exchange.csv"]
        out += (data / "exchange.csv").read_text().splitlines()[:6]
        out += ["", "$ head -6 data/wallet.csv"]
        out += (data / "wallet.csv").read_text().splitlines()[:6]
        return out

    def problems():
        w = (data / "wallet.csv").read_text().splitlines()
        out = ["$ grep -nE '1003|1010|32/13' data/wallet.csv"]
        for i, ln in enumerate(w, 1):
            if any(k in ln for k in ("1003", "1010", "32/13")):
                out.append(f"{i}:{ln}")
        return out

    summary_holder = {}

    def demo():
        import io
        from contextlib import redirect_stdout

        buf = io.StringIO()
        with redirect_stdout(buf):
            summary = run_reconciliation(store, data / "exchange.csv",
                                         data / "wallet.csv", "demo")
        summary_holder.update(summary)
        lines = ["$ python3 agent.py demo   # live on Archil"]
        lines += buf.getvalue().splitlines()
        lines += ["", f"  matched:            {summary['matched']}",
                  f"  amount mismatches:  {summary['amount_mismatch']}",
                  f"  missing in B:       {summary['missing_in_b']}",
                  f"  missing in A:       {summary['missing_in_a']}",
                  f"  duplicate ids in B: {summary['duplicates_in_b']}",
                  f"  unparseable in B:   {summary['unparseable_b']}"]
        return lines

    def report():
        run_id = summary_holder["run_id"]
        text = store.get(f"runs/{run_id}/report.md").decode()
        return ["$ python3 agent.py report"] + text.splitlines()[:22]

    def status():
        audit = store.get("audit.log").decode().strip().splitlines()
        out = ["$ python3 agent.py status",
               f"audit log on {store.describe()} — {len(audit)} runs:"]
        out += ["  " + ln for ln in audit]
        return out

    seg("heads", heads)
    seg("problems", problems)
    seg("demo", demo)
    seg("report", report)
    seg("status", status)

    out_dir = HERE / "video"
    out_dir.mkdir(exist_ok=True)
    (out_dir / "session.json").write_text(json.dumps(
        {"disk": store.describe(), "segments": segments}, indent=2))
    print("[capture] wrote video/session.json")


if __name__ == "__main__":
    main()
