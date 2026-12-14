#!/usr/bin/env python3
"""make_sample_data.py — deterministic synthetic ledger exports for the demo.

Generates data/exchange.csv (source A, fairly clean) and data/wallet.csv
(source B, deliberately messy: different headers, mixed date formats,
amounts with thousands separators and decimal commas, duplicates).

Planted discrepancies (the demo's ground truth):
  - 21 transactions match (20 by id, 1 via amount+date fallback)
  - 2 transactions in A are missing in B        (TX-1007, TX-1013)
  - 1 transaction in B is missing in A          (TX-2099, plus the 2 duplicate
                                                 copies surface as excess in B)
  - 1 amount mismatch                           (TX-1010: 250.00 vs 205.00)
  - 2 duplicate ids in B                        (TX-1003, TX-1018)
  - 1 transaction matches only via amount+date  (B uses ref W-8841 for TX-1015)
  - 1 unparseable row in B                      (bad date)

All data is synthetic. No real financial data is used anywhere in this repo.
"""

import csv
import random
from pathlib import Path

random.seed(20261214)

BASE = [
    # tx_id, date(iso), amount, currency, description
    ("TX-1001", "2026-12-01", "120.50", "EUR", "Card payment"),
    ("TX-1002", "2026-12-01", "45.00", "EUR", "Subscription"),
    ("TX-1003", "2026-12-02", "899.99", "EUR", "Equipment"),
    ("TX-1004", "2026-12-02", "12.30", "EUR", "Coffee"),
    ("TX-1005", "2026-12-03", "1500.00", "EUR", "Invoice 1042"),
    ("TX-1006", "2026-12-03", "67.89", "EUR", "Utilities"),
    ("TX-1007", "2026-12-04", "230.00", "EUR", "Freelance payout"),   # missing in B
    ("TX-1008", "2026-12-04", "9.99", "EUR", "App purchase"),
    ("TX-1009", "2026-12-05", "340.25", "EUR", "Travel"),
    ("TX-1010", "2026-12-05", "250.00", "EUR", "Consulting"),          # amount mismatch
    ("TX-1011", "2026-12-06", "78.40", "EUR", "Groceries"),
    ("TX-1012", "2026-12-06", "500.00", "EUR", "Transfer in"),
    ("TX-1013", "2026-12-07", "64.20", "EUR", "Refund"),               # missing in B
    ("TX-1014", "2026-12-07", "19.95", "EUR", "Streaming"),
    ("TX-1015", "2026-12-08", "412.00", "EUR", "Invoice 1043"),         # B ref differs
    ("TX-1016", "2026-12-08", "88.10", "EUR", "Pharmacy"),
    ("TX-1017", "2026-12-09", "1250.75", "EUR", "Invoice 1044"),
    ("TX-1018", "2026-12-09", "33.33", "EUR", "Books"),                 # duplicated in B
    ("TX-1019", "2026-12-10", "210.00", "EUR", "Course"),
    ("TX-1020", "2026-12-10", "54.60", "EUR", "Transport"),
    ("TX-1021", "2026-12-11", "720.00", "EUR", "Invoice 1045"),
    ("TX-1022", "2026-12-11", "15.25", "EUR", "Snacks"),
    ("TX-1023", "2026-12-12", "96.80", "EUR", "Internet"),
    ("TX-1024", "2026-12-12", "610.40", "EUR", "Invoice 1046"),
]

MISSING_IN_B = {"TX-1007", "TX-1013"}
AMOUNT_MISMATCH = {"TX-1010": "205.00"}
RENAMED_IN_B = {"TX-1015": "W-8841"}
DUPLICATED_IN_B = {"TX-1003", "TX-1018"}
EXTRA_IN_B = ("TX-2099", "2026-12-09", "175.00", "EUR", "Unknown credit")


def messy_date(iso: str, i: int) -> str:
    y, m, d = iso.split("-")
    style = i % 3
    if style == 0:
        return f"{d}/{m}/{y}"          # DD/MM/YYYY
    if style == 1:
        return f"{y}-{m}-{d} 09:41:07"  # ISO + time
    return f"{d}-{m}-{y}"               # DD-MM-YYYY


def messy_amount(amount: str, i: int) -> str:
    style = i % 3
    if style == 0:
        # thousands separator: 1,250.75
        whole, _, frac = amount.partition(".")
        whole = f"{int(whole):,}"
        return f"{whole}.{frac}"
    if style == 1:
        # decimal comma: 1250,75
        return amount.replace(".", ",")
    return amount


def main() -> None:
    out = Path(__file__).parent / "data"
    out.mkdir(exist_ok=True)

    with open(out / "exchange.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["tx_id", "date", "amount", "currency", "description"])
        for row in BASE:
            w.writerow(row)

    b_rows = []
    for i, (tx, dt, amt, ccy, desc) in enumerate(BASE):
        if tx in MISSING_IN_B:
            continue
        tx_b = RENAMED_IN_B.get(tx, tx)
        amt_b = AMOUNT_MISMATCH.get(tx, amt)
        b_rows.append([tx_b, messy_date(dt, i), messy_amount(amt_b, i), ccy, desc])
        if tx in DUPLICATED_IN_B:
            b_rows.append([tx_b, messy_date(dt, i), messy_amount(amt_b, i), ccy, desc])
    tx, dt, amt, ccy, desc = EXTRA_IN_B
    b_rows.append([tx, messy_date(dt, 1), amt, ccy, desc])
    b_rows.append(["TX-3000", "32/13/2026", "10.00", "EUR", "Broken export row"])
    random.shuffle(b_rows)

    with open(out / "wallet.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["reference", "value_date", "value", "asset", "memo"])
        for row in b_rows:
            w.writerow(row)

    print(f"wrote {out / 'exchange.csv'} ({len(BASE)} rows)")
    print(f"wrote {out / 'wallet.csv'} ({len(b_rows)} rows)")


if __name__ == "__main__":
    main()
