# ReconAgent — ledger reconciliation agent on Archil

**ReconAgent** reconciles two messy ledger exports (for example an exchange
export and a wallet export) and reports every discrepancy: matched
transactions, amount mismatches, transactions missing on either side,
duplicate ids, and unparseable rows.

All of the agent's working data lives on an **Archil disk**, and the
reconciliation itself runs **serverless on Archil** (`disk.exec`), right
next to the data. Reports and an append-only audit log persist on the
disk, so every run — by this agent or another instance — sees the full
history.

Built for the [Archil Holiday Hackathon](https://archil.com/holiday-hackathon)
by LumiaProAI.

## What it does

1. Uploads the two CSV exports to the disk (`raw/<run>/a.csv`, `raw/<run>/b.csv`).
2. Uploads `reconcile.py` to the disk (`bin/reconcile.py`) — the agent ships
   its own program next to its data.
3. Executes the reconciliation on Archil with the disk mounted at
   `/mnt/archil` (serverless exec, `python:3.13` image).
4. Fetches `runs/<run>/summary.json` + `runs/<run>/report.md` from the disk.
5. Appends one line per run to `audit.log` on the disk.

The reconciliation core (`reconcile.py`) is pure Python stdlib — no
dependencies — and handles real-world export mess:

- different column names (`tx_id` vs `reference`, `amount` vs `value`, …)
- mixed date formats (`2026-12-01`, `01/12/2026`, `01-12-2026`, epoch, …)
- messy amounts (`1,234.56`, `1234,56`, `-€99.90`, `(12.00)`)
- matching by transaction id, with an amount+date fallback when ids differ
- bad rows are reported, never fatal

## How it uses Archil

| Archil feature | How ReconAgent uses it |
|---|---|
| **Disks** (object API) | Persistent home for inputs, the reconciliation program, per-run reports, and the audit log (`put_object` / `get_object`) |
| **Serverless execution** (`disk.exec`) | Runs `reconcile.py` in a microVM with the disk mounted — compute next to the data, outputs committed back to the disk |
| **Disk reuse** | The agent finds or creates one named disk (`lumia-recon-agent`) and reuses it, so history accumulates across runs |

## Quickstart (dry-run, no account needed)

Dry-run mode mimics the disk + exec contract with a local directory, so
you can try everything before touching the cloud:

```bash
git clone https://github.com/Chaly-87/lumia-archil-agent.git
cd lumia-archil-agent

python3 agent.py demo        # generates sample data, reconciles, reports
python3 agent.py status      # audit log from the (local) disk
python3 agent.py report      # latest reconciliation report
```

Expected demo result (the sample data plants known discrepancies):

```
  matched:            21
  amount mismatches:  1
  missing in B:       2
  missing in A:       3
  duplicate ids in B: ['1003', '1018']
  unparseable in B:   1
```

## Live mode (on Archil)

```bash
pip install archil
export ARCHIL_API_KEY="..."          # from console.archil.com
export ARCHIL_REGION="aws-us-east-1" # optional, this is the default

python3 agent.py demo
python3 agent.py run --a my-exchange.csv --b my-wallet.csv --label december
```

In live mode the agent creates (or reuses) the `lumia-recon-agent` disk,
uploads the inputs and `reconcile.py`, runs the reconciliation with
`disk.exec`, and reads the report back. Run it twice and `status` shows
both runs in the audit log that lives on the disk.

Two live backends ship in `storage.py`:

- `ArchilStore` — the official Python SDK (`pip install archil`), used by
  `agent.py` when `ARCHIL_API_KEY` is set.
- `ArchilRestStore` — stdlib-only, talks to the Control Plane REST API
  directly (`GET/POST /api/disks`, `POST /api/disks/{id}/exec`) and moves
  files through serverless exec. `live_run.py` uses it, so the demo below
  needs no SDK install:

```bash
export ARCHIL_API_KEY="..."
python3 live_run.py    # two live runs + audit-log persistence proof
```

## Live run (verified 2026-12-14)

Executed against the real Archil platform (region `aws-us-east-1`, disk
`lumia-recon-agent`):

- Disk created via `POST /api/disks`; exec smoke test returned Python
  3.13.18 with cwd `/mnt/archil` (queue 1558 ms, execute 62 ms).
- Three live reconciliation runs completed; each matched the planted
  ground truth exactly: **21 matched, 1 amount mismatch (TX-1010,
  diff 45.00), 2 missing in B, 3 missing in A, duplicates 1003/1018,
  1 unparseable row**.
- `audit.log` on the disk accumulated one line per run — the second and
  third runs saw the previous history, proving persistence across
  serverless exec calls.
- Full timestamped log: `logs/live-run.log`; report fetched back from
  the disk: `logs/live-report.md`. Billing after the runs:
  `billedCost` $0.00 (within plan grants).

## Tests

```bash
python3 -m unittest discover -s tests -v
```

10 tests cover amount/date/id normalization, the planted-discrepancy
ground truth, report generation, the storage contract, and a full
agent dry-run end to end.

## Project layout

```
agent.py            CLI agent (demo / run / status / report)
reconcile.py        reconciliation core (stdlib only, runs on the disk)
storage.py          LocalStore (dry-run) + ArchilStore (SDK) + ArchilRestStore (REST) backends
live_run.py         two live runs + persistence proof, fully logged
make_sample_data.py deterministic synthetic exports with planted discrepancies
data/               sample CSVs (synthetic — no real financial data)
tests/              unittest suite
logs/               test, dry-run and live-run evidence
video/              demo-video capture + render scripts
```

## Sample report

```markdown
# Reconciliation report — demo-20261214T205857451Z

| Result | Count |
|---|---|
| Matched | 21 |
| Amount mismatches | 1 |
| Missing in B | 2 |
| Missing in A | 3 |
| Duplicate ids in B | 2 |
| Unparseable rows in B | 1 |

## Amount mismatches
- `1010`: A=250.00 EUR vs B=205.00 EUR (diff 45.00)
```

## License

MIT. All sample data is synthetic.
