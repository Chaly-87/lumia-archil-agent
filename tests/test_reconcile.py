"""Tests for ReconAgent (stdlib unittest — no extra dependencies).

Run:  python3 -m unittest discover -s tests -v
"""

import json
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import make_sample_data
import reconcile
from storage import LocalStore


class TestParsing(unittest.TestCase):
    def test_amount_formats(self):
        self.assertEqual(reconcile.parse_amount("1,234.56"), Decimal("1234.56"))
        self.assertEqual(reconcile.parse_amount("1234,56"), Decimal("1234.56"))
        self.assertEqual(reconcile.parse_amount("-€99.90"), Decimal("-99.90"))
        self.assertEqual(reconcile.parse_amount("(12.00)"), Decimal("-12.00"))
        self.assertEqual(reconcile.parse_amount(" 1 500.00 "), Decimal("1500.00"))

    def test_date_formats(self):
        from datetime import date
        self.assertEqual(reconcile.parse_date("2026-12-01"), date(2026, 12, 1))
        self.assertEqual(reconcile.parse_date("01/12/2026"), date(2026, 12, 1))
        self.assertEqual(reconcile.parse_date("01-12-2026"), date(2026, 12, 1))
        self.assertEqual(reconcile.parse_date("2026-12-01 09:41:07"), date(2026, 12, 1))
        with self.assertRaises(ValueError):
            reconcile.parse_date("32/13/2026")

    def test_id_normalization(self):
        self.assertEqual(reconcile.normalize_id(" tx-1001 "), "1001")
        self.assertEqual(reconcile.normalize_id("TX-1001"), "1001")
        self.assertEqual(reconcile.normalize_id("#A9"), "A9")


class TestReconcileSampleData(unittest.TestCase):
    """Ground truth planted by make_sample_data.py."""

    @classmethod
    def setUpClass(cls):
        make_sample_data.main()
        data = Path(__file__).parent.parent / "data"
        cls.summary = reconcile.reconcile(
            reconcile.load_csv(data / "exchange.csv"),
            reconcile.load_csv(data / "wallet.csv"),
        )

    def test_counts(self):
        s = self.summary
        self.assertEqual(s["a_rows"], 24)
        self.assertEqual(s["matched"], 21)          # 20 by id + 1 by amount+date
        self.assertEqual(s["amount_mismatch"], 1)   # TX-1010
        self.assertEqual(s["missing_in_b"], 2)      # TX-1007, TX-1013
        self.assertEqual(s["missing_in_a"], 3)      # TX-2099 + 2 duplicate leftovers
        self.assertEqual(s["duplicates_in_b"], ["1003", "1018"])
        self.assertEqual(s["duplicates_in_a"], [])
        self.assertEqual(s["unparseable_b"], 1)     # broken date row
        self.assertEqual(s["unparseable_a"], 0)

    def test_mismatch_detail(self):
        m = self.summary["details"]["amount_mismatches"][0]
        self.assertEqual(m["tx_id"], "1010")
        self.assertEqual(m["diff"], "45.00")

    def test_fallback_match(self):
        how = {m["tx_id"]: m["how"] for m in self.summary["details"]["matched"]}
        self.assertEqual(how.get("1015"), "amount+date")

    def test_missing_ids(self):
        missing_b = {m["tx_id"] for m in self.summary["details"]["missing_in_b"]}
        self.assertEqual(missing_b, {"1007", "1013"})
        missing_a = {m["tx_id"] for m in self.summary["details"]["missing_in_a"]}
        self.assertIn("2099", missing_a)


class TestReport(unittest.TestCase):
    def test_report_and_summary_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            data = Path(__file__).parent.parent / "data"
            rc = reconcile.main(["--a", str(data / "exchange.csv"),
                                 "--b", str(data / "wallet.csv"),
                                 "--out-dir", str(out), "--label", "test"])
            self.assertEqual(rc, 0)
            summary = json.loads((out / "summary.json").read_text())
            self.assertEqual(summary["label"], "test")
            report = (out / "report.md").read_text()
            self.assertIn("Amount mismatches", report)
            self.assertIn("1010", report)


class TestLocalStoreAndAgentDryRun(unittest.TestCase):
    def test_store_roundtrip_and_exec(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = LocalStore(tmp)
            store.put("notes/hello.txt", "hello")
            self.assertTrue(store.exists("notes/hello.txt"))
            self.assertEqual(store.get("notes/hello.txt").decode(), "hello")
            store.append("notes/hello.txt", " world")
            self.assertEqual(store.get("notes/hello.txt").decode(), "hello world")
            code, stdout, _ = store.exec("cat notes/hello.txt")
            self.assertEqual(code, 0)
            self.assertEqual(stdout, "hello world")

    def test_agent_demo_end_to_end_dry_run(self):
        import agent
        with tempfile.TemporaryDirectory() as tmp:
            store = LocalStore(tmp)
            data = Path(__file__).parent.parent / "data"
            summary = agent.run_reconciliation(
                store, data / "exchange.csv", data / "wallet.csv", "test")
            self.assertEqual(summary["matched"], 21)
            self.assertTrue(store.exists(f"runs/{summary['run_id']}/report.md"))
            audit = store.get("audit.log").decode()
            self.assertIn("matched=21", audit)


if __name__ == "__main__":
    unittest.main()
