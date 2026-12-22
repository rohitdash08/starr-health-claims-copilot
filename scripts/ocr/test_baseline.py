# /// script
# requires-python = ">=3.12"
# dependencies = ["pillow==13.0.0", "pypdfium2==5.13.0"]
# ///
import unittest

from baseline import classify, extract


def parse(*texts):
    return extract([{"text": text} for text in texts])


class ExtractionTests(unittest.TestCase):
    def test_categories(self):
        for text, kind in [
            ("Final bill", "bill"),
            ("DISCHARGE SUMMARY", "discharge"),
            ("Member: A", "id"),
            ("Rx Tab", "prescription"),
            ("Total WBC", "other"),
            ("", "other"),
        ]:
            with self.subTest(kind=kind):
                self.assertEqual(classify(text), kind)

    def test_balance_and_source(self):
        page = parse(
            "Invoice",
            "Particulars Amount",
            "Room 1,000.10",
            "Diet 0.20",
            "TOTAL 1,000.30",
            "Footer 4.00",
        )
        self.assertEqual(page["reconciliation"], "balanced")
        self.assertEqual([i["line"] for i in page["items"]], [2, 3])
        self.assertEqual(page["fields"][0]["line"], 4)

    def test_mismatch(self):
        page = parse("Invoice", "Particulars Amount", "Room 100.00", "Total 900.00")
        self.assertEqual(page["reconciliation"], "review")
        self.assertEqual(page["fields"][0]["value"], "900.00")

    def test_bad_money(self):
        for value in ["1,00.00", "1O0.00", "-100.00", "100"]:
            page = parse(
                "Invoice", "Particulars Amount", "Room 100.00", "Total " + value
            )
            self.assertEqual(page["reconciliation"], "unknown")
            self.assertFalse(page["fields"])

    def test_no_table(self):
        self.assertEqual(parse("Invoice", "Total 10.00")["reconciliation"], "unknown")

    def test_conflicts_preserved(self):
        page = parse(
            "Admitted: 2026-11-02", "Admitted: 2026-11-03", "Discharged: 2026-11-01"
        )
        self.assertEqual([f["line"] for f in page["fields"]], [0, 1, 2])

    def test_invalid_calendar_date(self):
        self.assertFalse(parse("Discharged: 2026-02-30")["fields"])

    def test_names_and_diagnosis(self):
        page = parse("Patient: A B Collected: 2026-01-02", "Diagnosis: Fever")
        self.assertEqual([f["value"] for f in page["fields"]], ["A B", "Fever"])

    def test_unreadable_item(self):
        page = parse(
            "Invoice", "Particulars Amount", "Room 100.00", "Food 1O.00", "Total 100.00"
        )
        self.assertEqual(page["reconciliation"], "unknown")


if __name__ == "__main__":
    unittest.main()
