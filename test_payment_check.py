"""Checks the logic with small made-up numbers; nothing here is real company data."""
import unittest
from datetime import date

import payment_check as pc


def fact(end, val, filed, start=None, form="10-K"):
    entry = {"end": end, "val": val, "filed": filed, "form": form, "accn": "0000000001-00-000001"}
    return {**entry, "start": start} if start else entry


def company(owed, cost):
    return {"facts": {"us-gaap": {
        "AccountsPayableCurrent": {"units": {"USD": owed}},
        "CostOfRevenue": {"units": {"USD": cost}},
    }}}


class DaysToPay(unittest.TestCase):
    def test_formula(self):
        rows = pc.days_to_pay(company(
            [fact("2025-12-31", 100, "2026-02-01")],
            [fact("2025-12-31", 365, "2026-02-01", "2025-01-01")]))
        self.assertEqual(rows[0]["days"], 100)

    def test_ignores_quarters_and_quarterly_reports(self):
        rows = pc.days_to_pay(company(
            [fact("2025-12-31", 100, "2026-02-01"), fact("2025-12-31", 999, "2026-05-01", form="10-Q")],
            [fact("2025-12-31", 90, "2026-02-01", "2025-10-01"), fact("2025-12-31", 365, "2026-02-01", "2025-01-01")]))
        self.assertEqual([r["days"] for r in rows], [100])

    def test_later_correction_wins(self):
        rows = pc.days_to_pay(company(
            [fact("2025-12-31", 200, "2027-02-01"), fact("2025-12-31", 100, "2026-02-01")],
            [fact("2025-12-31", 365, "2026-02-01", "2025-01-01")]))
        self.assertEqual(rows[0]["days"], 200)

    def test_skips_costs_without_a_start_date(self):
        rows = pc.days_to_pay(company(
            [fact("2025-12-31", 100, "2026-02-01")],
            [fact("2025-12-31", 365, "2026-02-01", "2025-01-01"), fact("2025-12-31", 7, "2026-03-01")]))
        self.assertEqual([r["days"] for r in rows], [100])

    def test_missing_figures(self):
        self.assertEqual(pc.days_to_pay({}), [])


class FindCompany(unittest.TestCase):
    COMPANIES = {1: "TARGET CORP", 2: "Target Hospitality Corp.", 3: "THE HOME DEPOT, INC."}

    def ids(self, query):
        return [cik for cik, _ in pc.find_company(query, self.COMPANIES)]

    def test_matching(self):
        self.assertEqual(self.ids("Target"), [1])
        self.assertEqual(self.ids("home depot"), [3])
        self.assertEqual(self.ids("hospitality"), [2])
        self.assertEqual(self.ids("nobody"), [])
        self.assertEqual(self.ids("Inc"), [])


class Describe(unittest.TestCase):
    def row(self, end, days):
        return {"year_end": end, "days": days}

    def test_trend_and_comparison(self):
        text = "\n".join(pc.describe("X", [self.row("2022-12-31", 40), self.row("2025-12-31", 60)],
                                     [10, 50, 70, 90], date(2026, 12, 23)))
        self.assertIn("20 days longer", text)
        self.assertIn("longer than 50%", text)
        self.assertNotIn("Warning", text)

    def test_old_report_warns(self):
        self.assertIn("out of date", "\n".join(pc.describe("X", [self.row("2020-12-31", 40)], [], date(2026, 12, 23))))


if __name__ == "__main__":
    unittest.main()
