import unittest
from datetime import date

from railgo.parser.utils.rundays import select_begin_day


class SelectBeginDayTest(unittest.TestCase):
    def test_today_is_a_valid_begin_day(self):
        self.assertEqual(
            select_begin_day(["20261218", "20261219"], date(2026, 12, 18)),
            "20261218",
        )

    def test_today_only_service_is_kept(self):
        self.assertEqual(
            select_begin_day(["20261218"], date(2026, 12, 18)),
            "20261218",
        )

    def test_no_upcoming_day_returns_none(self):
        self.assertIsNone(
            select_begin_day(["20261216", "20261217"], date(2026, 12, 18))
        )

    def test_earliest_upcoming_day_is_selected(self):
        self.assertEqual(
            select_begin_day(["20261221", "20261219", "20261220"], date(2026, 12, 18)),
            "20261219",
        )


if __name__ == "__main__":
    unittest.main()
