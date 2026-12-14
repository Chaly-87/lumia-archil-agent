#!/usr/bin/env python3
"""reconcile.py — ledger reconciliation core (pure stdlib, no dependencies).

Reads two messy CSV exports (e.g. an exchange export and a wallet export),
normalizes them, matches transactions, and classifies every row as:
  matched / amount_mismatch / missing_in_b / missing_in_a / duplicate

Writes summary.json + report.md into --out-dir and prints the summary JSON
to stdout. Designed to run anywhere Python 3.10+ runs — locally, or inside
an Archil serverless exec with the disk mounted at /mnt/archil.
"""

import argparse
import csv
import json
import re
import sys
from collections import Counter
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

# ---------------------------------------------------------------------------
# Normalization helpers
# ---------------------------------------------------------------------------

_ID_ALIASES = {"tx_id", "txid", "id", "reference", "ref", "transaction_id", "hash"}
_DATE_ALIASES = {"date", "time", "timestamp", "datetime", "created_at", "value_date"}
_AMOUNT_ALIASES = {"amount", "value", "quantity", "qty", "net_amount", "total"}
_CURRENCY_ALIASES = {"currency", "asset", "ccy", "symbol"}
_DESC_ALIASES = {"description", "memo", "note", "type", "label"}


def _pick(row: dict, aliases: set) -> str:
    for key, value in row.items():
        if key is not None and key.strip().lower() in aliases:
            return (value or "").strip()
    return ""


def normalize_id(raw: str) -> str:
    """Uppercase, strip whitespace and common prefixes (TX-, #, 0x)."""
    s = (raw or "").strip().upper()
    s = re.sub(r"^(TX[-_]?|#|0X)", "", s)
    return s.strip()


def parse_amount(raw: str) -> Decimal:
    """Parse messy amounts: '1,234.56', '1 234,56', '-€99.90', '(12.00)'."""
    s = (raw or "").strip()
    if not s:
        raise InvalidOperation("empty amount")
    negative = False
    if s.startswith("(") and s.endswith(")"):
        negative = True
        s = s[1:-1]
    s = re.sub(r"[€$£\s]", "", s)
    if s.startswith("-"):
        negative = True
        s = s[1:]
    elif s.startswith("+"):
        s = s[1:]
    if "," in s and "." in s:
        # 1,234.56  -> comma is thousands separator
        s = s.replace(",", "")
    elif "," in s:
        # 1234,56 -> comma is decimal separator
        s = s.replace(",", ".")
    value = Decimal(s)
    return -value if negative else value


_DATE_FORMATS = (
    "%Y-%m-%d",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
    "%d/%m/%Y",
    "%d-%m-%Y",
    "%m/%d/%Y",
    "%d %b %Y",
    "%Y/%m/%d",
)


def parse_date(raw: str) -> date:
    s = (raw or "").strip()
    if not s:
        raise ValueError("empty date")
    if re.fullmatch(r"\d{10}(\.\d+)?", s):  # epoch seconds
        return datetime.fromtimestamp(float(s), tz=timezone.utc).date()
    if re.fullmatch(r"\d{13}", s):  # epoch millis
        return datetime.fromtimestamp(int(s) / 1000, tz=timezone.utc).date()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"unrecognized date: {raw!r}")


def normalize_currency(raw: str) -> str:
    return (raw or "").strip().upper() or "UNKNOWN"


# ---------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------


def load_csv(path) -> list:
    """Load a CSV export into normalized transaction dicts.

    Rows that cannot be parsed are returned with parse_error set instead of
    crashing the run — a reconciliation agent must report bad data, not die.
    """
    rows = []
    with open(path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        for lineno, raw in enumerate(reader, start=2):
            entry = {
                "line": lineno,
                "tx_id": normalize_id(_pick(raw, _ID_ALIASES)),
                "currency": normalize_currency(_pick(raw, _CURRENCY_ALIASES)),
                "description": _pick(raw, _DESC_ALIASES),
                "date": None,
                "amount": None,
                "parse_error": None,
            }
            try:
                entry["date"] = parse_date(_pick(raw, _DATE_ALIASES))
                entry["amount"] = parse_amount(_pick(raw, _AMOUNT_ALIASES))
            except (ValueError, InvalidOperation) as exc:
                entry["parse_error"] = str(exc)
            rows.append(entry)
    return rows


# ---------------------------------------------------------------------------
# Matching
# ---------------------------------------------------------------------------


def reconcile(a_rows: list, b_rows: list,
              tolerance: Decimal = Decimal("0.01"),
              window_days: int = 3) -> dict:
    """Classify every transaction in A and B. Returns a summary dict."""
    a_ok = [r for r in a_rows if r["parse_error"] is None]
    b_ok = [r for r in b_rows if r["parse_error"] is None]
    a_bad = [r for r in a_rows if r["parse_error"] is not None]
    b_bad = [r for r in b_rows if r["parse_error"] is not None]

    # Duplicates: same normalized id appearing more than once in one file.
    def duplicates(rows):
        counts = Counter(r["tx_id"] for r in rows if r["tx_id"])
        return sorted(tx for tx, n in counts.items() if n > 1)

    dup_a = duplicates(a_ok)
    dup_b = duplicates(b_ok)

    b_by_id = {}
    for r in b_ok:
        if r["tx_id"]:
            b_by_id.setdefault(r["tx_id"], []).append(r)

    matched, mismatches, missing_in_b = [], [], []
    consumed_b = set()  # id() of B rows already paired

    # Pass 1 — exact id match.
    unmatched_a = []
    for r in a_ok:
        candidates = [c for c in b_by_id.get(r["tx_id"], []) if id(c) not in consumed_b]
        if r["tx_id"] and candidates:
            partner = candidates[0]
            consumed_b.add(id(partner))
            if r["currency"] == partner["currency"] and \
                    abs(r["amount"] - partner["amount"]) <= tolerance:
                matched.append({"tx_id": r["tx_id"], "how": "id",
                                "amount": str(r["amount"]), "currency": r["currency"]})
            else:
                mismatches.append({
                    "tx_id": r["tx_id"],
                    "a_amount": str(r["amount"]), "b_amount": str(partner["amount"]),
                    "a_currency": r["currency"], "b_currency": partner["currency"],
                    "diff": str(abs(r["amount"] - partner["amount"])),
                })
        else:
            unmatched_a.append(r)

    # Pass 2 — fallback: same currency, amount within tolerance, date in window.
    still_missing = []
    b_pool = [r for r in b_ok if id(r) not in consumed_b]
    for r in unmatched_a:
        partner = None
        for c in b_pool:
            if id(c) in consumed_b:
                continue
            if c["currency"] != r["currency"]:
                continue
            if abs(c["amount"] - r["amount"]) > tolerance:
                continue
            if abs((c["date"] - r["date"]).days) > window_days:
                continue
            partner = c
            break
        if partner is not None:
            consumed_b.add(id(partner))
            matched.append({"tx_id": r["tx_id"] or partner["tx_id"],
                            "how": "amount+date",
                            "amount": str(r["amount"]), "currency": r["currency"]})
        else:
            still_missing.append(r)

    missing_in_b = [
        {"tx_id": r["tx_id"], "amount": str(r["amount"]),
         "currency": r["currency"], "date": r["date"].isoformat()}
        for r in still_missing
    ]
    missing_in_a = [
        {"tx_id": r["tx_id"], "amount": str(r["amount"]),
         "currency": r["currency"], "date": r["date"].isoformat()}
        for r in b_ok if id(r) not in consumed_b
    ]

    return {
        "a_rows": len(a_rows), "b_rows": len(b_rows),
        "matched": len(matched),
        "amount_mismatch": len(mismatches),
        "missing_in_b": len(missing_in_b),
        "missing_in_a": len(missing_in_a),
        "duplicates_in_a": dup_a,
        "duplicates_in_b": dup_b,
        "unparseable_a": len(a_bad),
        "unparseable_b": len(b_bad),
        "details": {
            "matched": matched,
            "amount_mismatches": mismatches,
            "missing_in_b": missing_in_b,
            "missing_in_a": missing_in_a,
            "unparseable_a": [{"line": r["line"], "error": r["parse_error"]} for r in a_bad],
            "unparseable_b": [{"line": r["line"], "error": r["parse_error"]} for r in b_bad],
        },
    }


# ---------------------------------------------------------------------------
# Reporting
# ---------------------------------------------------------------------------


def build_report(summary: dict, a_name: str, b_name: str, label: str) -> str:
    d = summary["details"]
    lines = [
        f"# Reconciliation report — {label}",
        "",
        f"- Source A: `{a_name}` ({summary['a_rows']} rows)",
        f"- Source B: `{b_name}` ({summary['b_rows']} rows)",
        "",
        "## Summary",
        "",
        "| Result | Count |",
        "|---|---|",
        f"| Matched | {summary['matched']} |",
        f"| Amount mismatches | {summary['amount_mismatch']} |",
        f"| Missing in B | {summary['missing_in_b']} |",
        f"| Missing in A | {summary['missing_in_a']} |",
        f"| Duplicate ids in A | {len(summary['duplicates_in_a'])} |",
        f"| Duplicate ids in B | {len(summary['duplicates_in_b'])} |",
        f"| Unparseable rows in A | {summary['unparseable_a']} |",
        f"| Unparseable rows in B | {summary['unparseable_b']} |",
        "",
    ]
    if d["amount_mismatches"]:
        lines += ["## Amount mismatches", ""]
        for m in d["amount_mismatches"]:
            lines.append(
                f"- `{m['tx_id']}`: A={m['a_amount']} {m['a_currency']} "
                f"vs B={m['b_amount']} {m['b_currency']} (diff {m['diff']})")
        lines.append("")
    if d["missing_in_b"]:
        lines += ["## In A but missing in B", ""]
        for m in d["missing_in_b"]:
            lines.append(f"- `{m['tx_id']}` {m['amount']} {m['currency']} on {m['date']}")
        lines.append("")
    if d["missing_in_a"]:
        lines += ["## In B but missing in A", ""]
        for m in d["missing_in_a"]:
            lines.append(f"- `{m['tx_id']}` {m['amount']} {m['currency']} on {m['date']}")
        lines.append("")
    if summary["duplicates_in_a"] or summary["duplicates_in_b"]:
        lines += ["## Duplicate transaction ids", ""]
        for tx in summary["duplicates_in_a"]:
            lines.append(f"- A: `{tx}`")
        for tx in summary["duplicates_in_b"]:
            lines.append(f"- B: `{tx}`")
        lines.append("")
    if d["unparseable_a"] or d["unparseable_b"]:
        lines += ["## Unparseable rows", ""]
        for u in d["unparseable_a"]:
            lines.append(f"- A line {u['line']}: {u['error']}")
        for u in d["unparseable_b"]:
            lines.append(f"- B line {u['line']}: {u['error']}")
        lines.append("")
    if not (d["amount_mismatches"] or d["missing_in_b"] or d["missing_in_a"]
            or summary["duplicates_in_a"] or summary["duplicates_in_b"]):
        lines += ["All transactions reconciled cleanly. ✅", ""]
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Reconcile two ledger CSV exports.")
    parser.add_argument("--a", required=True, help="CSV export A (e.g. exchange)")
    parser.add_argument("--b", required=True, help="CSV export B (e.g. wallet)")
    parser.add_argument("--out-dir", default="out", help="directory for summary.json + report.md")
    parser.add_argument("--label", default="run", help="label for this reconciliation run")
    parser.add_argument("--tolerance", default="0.01", help="amount tolerance (default 0.01)")
    parser.add_argument("--window-days", type=int, default=3,
                        help="date window for fallback matching (default 3)")
    args = parser.parse_args(argv)

    a_rows = load_csv(args.a)
    b_rows = load_csv(args.b)
    summary = reconcile(a_rows, b_rows,
                        tolerance=Decimal(args.tolerance),
                        window_days=args.window_days)
    summary["label"] = args.label
    summary["a_file"] = str(args.a)
    summary["b_file"] = str(args.b)

    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    (out / "report.md").write_text(
        build_report(summary, Path(args.a).name, Path(args.b).name, args.label),
        encoding="utf-8")

    print(json.dumps({k: summary[k] for k in
                      ("label", "a_rows", "b_rows", "matched", "amount_mismatch",
                       "missing_in_b", "missing_in_a", "duplicates_in_a",
                       "duplicates_in_b", "unparseable_a", "unparseable_b")}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
