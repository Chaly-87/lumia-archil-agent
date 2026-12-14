# Reconciliation report — demo-20261214T210533516Z

- Source A: `a.csv` (24 rows)
- Source B: `b.csv` (26 rows)

## Summary

| Result | Count |
|---|---|
| Matched | 21 |
| Amount mismatches | 1 |
| Missing in B | 2 |
| Missing in A | 3 |
| Duplicate ids in A | 0 |
| Duplicate ids in B | 2 |
| Unparseable rows in A | 0 |
| Unparseable rows in B | 1 |

## Amount mismatches

- `1010`: A=250.00 EUR vs B=205.00 EUR (diff 45.00)

## In A but missing in B

- `1007` 230.00 EUR on 2026-12-04
- `1013` 64.20 EUR on 2026-12-07

## In B but missing in A

- `1018` 33.33 EUR on 2026-12-09
- `2099` 175.00 EUR on 2026-12-09
- `1003` 899.99 EUR on 2026-12-02

## Duplicate transaction ids

- B: `1003`
- B: `1018`

## Unparseable rows

- B line 24: unrecognized date: '32/13/2026'
