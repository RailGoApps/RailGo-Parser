import unittest
from unittest import mock

from railgo.parser.parse import train
from railgo.parser.reporting import BatchReport


class FakeResponse(object):
    def __init__(self, payload):
        self.payload = payload

    def json(self):
        return self.payload


class TrainListEnumerationTests(unittest.TestCase):
    def run_list(self, outcomes):
        report = BatchReport()
        with mock.patch.object(train, "TRAIN_KIND_KEYWORDS", ["G"]), \
                mock.patch.object(train, "get", side_effect=outcomes), \
                mock.patch.object(train.time, "sleep"), \
                mock.patch.object(train.LOGGER, "exception"):
            items = list(train.getTrainList(report.train_enumeration))
        return items, report

    def test_valid_records_are_deduplicated_and_counted(self):
        outcomes = [
            FakeResponse({"data": [{"train_code": "G1", "ticket_no": "G1"}]})
            for _ in range(7)
        ]

        items, report = self.run_list(outcomes)

        self.assertEqual([item.code for item in items], ["G1"])
        self.assertEqual(report.train_enumeration.request_total, 7)
        self.assertEqual(report.train_enumeration.request_failed, 0)
        self.assertEqual(report.train_enumeration.record_total, 1)
        self.assertEqual(report.train_enumeration.record_failed, 0)

    def test_single_bad_record_is_soft_and_keeps_its_key(self):
        outcomes = []
        next_code = 1
        for _ in range(6):
            valid_cars = []
            for _ in range(10):
                code = "G{}".format(next_code)
                next_code += 1
                valid_cars.append({"train_code": code, "ticket_no": code})
            outcomes.append(FakeResponse({"data": valid_cars}))
        outcomes.append(FakeResponse({"data": [{"train_code": "G999"}]}))

        items, report = self.run_list(outcomes)

        self.assertEqual(len(items), 60)
        self.assertEqual(report.train_enumeration.request_failed, 0)
        self.assertEqual(report.train_enumeration.record_total, 61)
        self.assertEqual(report.train_enumeration.record_failed, 1)
        self.assertEqual(report.train_enumeration.fatal_issues, [])
        self.assertIn(
            "G999", report.carry_forward_keys()["trains"]
        )

    def test_request_failure_is_fatal(self):
        valid = FakeResponse({
            "data": [{"train_code": "G1", "ticket_no": "G1"}]
        })
        outcomes = [ConnectionError("upstream unavailable")] + [valid] * 6

        items, report = self.run_list(outcomes)

        self.assertEqual([item.code for item in items], ["G1"])
        self.assertEqual(report.train_enumeration.record_total, 1)
        self.assertEqual(report.train_enumeration.request_failed, 1)
        self.assertEqual(len(report.train_enumeration.fatal_issues), 1)
        self.assertIn(
            "upstream unavailable",
            report.train_enumeration.fatal_issues[0].message,
        )


if __name__ == "__main__":
    unittest.main()
