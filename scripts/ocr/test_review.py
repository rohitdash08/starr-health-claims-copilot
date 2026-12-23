# /// script
# requires-python = ">=3.12"
# dependencies = ["pillow==13.0.0", "pypdfium2==5.13.0"]
# ///
import unittest

from review import analyze, review


def page(*texts, digest="a", confidence=90):
    return dict(
        analyze(
            [{"text": s, "confidence": confidence, "box": [0, 0, 1, 1]} for s in texts]
        ),
        digest=digest,
    )


class ReviewTests(unittest.TestCase):
    def test_total(self):
        for raw in ["TOTAL 143 , 800.00", "_ TOTAL , 143,800.00", "TOTAL ; 143,800.00"]:
            result = page("Invoice", raw)
            self.assertEqual(result["fields"][0]["value"], "143800.00")
            self.assertEqual(result["lines"][1]["text"], raw)
            self.assertEqual(result["changes"][0]["line"], 1)

    def test_diagnosis(self):
        result = page(": Diagnosis: Dengue fever (A90)")
        self.assertEqual(result["fields"][0]["value"], "Dengue fever (A90)")

    def test_isolated_punctuation(self):
        for text in ["TOTAL . 123,300.00", "TOTAL ' 123,300.00"]:
            self.assertEqual(page("Invoice", text)["fields"][0]["value"], "123300.00")
        self.assertFalse(page("Invoice", "TOTAL .123.00")["fields"])

    def test_preserve_code(self):
        self.assertIn(
            "verify_diagnosis_code", page("Diagnosis; Typhoid (AO1.0)")["issues"]
        )
        self.assertEqual(
            page("Diagnosis; Typhoid (AO1.0)")["fields"][0]["value"], "Typhoid (AO1.0)"
        )

    def test_name_edges(self):
        self.assertNotIn(
            "conflict_patient_name",
            review({"A": [page("Name: A", "Member: | A")]})["A"],
        )

    def test_no_guess(self):
        for raw in [
            "TOTAL -100.00",
            "TOTAL 1O0.00",
            "TOTAL 12,34.00",
            "Subtotal 123.00",
            "TOTAL 2 000.00",
        ]:
            self.assertFalse(page("Invoice", raw)["fields"])

    def test_mismatch(self):
        result = page("Invoice", "Particulars Amount", "Room 100.00", "TOTAL 900.00")
        self.assertIn("check_bill_review", result["issues"])
        self.assertEqual(result["fields"][0]["value"], "900.00")

    def test_same_invoice_different_pixels(self):
        a = page("Invoice", "Bill No: INV/2026/001")
        b = page("Invoice", "Bill No: INV/2026/001", digest="b")
        result = review({"A": [a], "B": [b]})
        for flags in result.values():
            self.assertIn("cross_claim_bill_invoice", flags)
            self.assertNotIn("cross_claim_bill_pixels", flags)

    def test_same_claim(self):
        a = page("Invoice")
        self.assertIn("repeated_bill_pixels", review({"A": [a, a]})["A"])

    def test_same_amount_is_insufficient(self):
        a = page("Invoice", "TOTAL 100.00")
        b = page("Invoice", "TOTAL 100.00", digest="b")
        self.assertFalse(
            any("cross_claim" in f for f in review({"A": [a], "B": [b]})["A"])
        )

    def test_conflicting_names_and_dates(self):
        result = review(
            {
                "A": [
                    page(
                        "Patient: A",
                        "Name: B",
                        "Admitted: 2026-01-02",
                        "Discharged: 2026-01-01",
                    )
                ]
            }
        )
        self.assertTrue({"conflict_patient_name", "check_dates"} <= result["A"])

    def test_low_confidence_is_not_fraud(self):
        a = page("Name: A", confidence=30)
        self.assertEqual(review({"A": [a]})["A"], {"missing_fields"})
        self.assertIn(
            "verify_printed_total",
            page("Invoice", "TOTAL 100.00", confidence=20)["issues"],
        )

    def test_uncertainty(self):
        self.assertIn("low_ocr_confidence", page("Name: A", confidence=10)["issues"])
        self.assertIn("unreadable_page", page()["issues"])


if __name__ == "__main__":
    unittest.main()
