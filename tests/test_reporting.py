import unittest

from railgo.parser.errors import BatchAbortedError, SkipRecord
from railgo.parser.models.station import StationModel
from railgo.parser.models.train import TrainModel
from railgo.parser.reporting import (
    BatchReport,
    validate_batch,
    validate_station_stage,
)


class EnumerationThresholdTests(unittest.TestCase):
    def make_report(self):
        report = BatchReport()
        report.station_total = report.station_ok = 1
        report.train_total = report.train_ok = 1
        return report

    def test_record_failure_within_threshold_is_allowed(self):
        report = self.make_report()
        report.station_enumeration.add_record_success(99)
        report.station_enumeration.add_record_failure(
            "bad station record", key="AAA", kind="station"
        )

        validate_station_stage(report)
        validate_batch(report)

        self.assertAlmostEqual(
            report.station_enumeration.record_failure_ratio, 0.01
        )
        self.assertIn("AAA", report.carry_forward_keys()["stations"])

    def test_record_failure_ratio_is_enforced(self):
        report = self.make_report()
        report.train_enumeration.add_record_success(8)
        report.train_enumeration.add_record_failure(
            "bad train record", key="G1", kind="train"
        )
        report.train_enumeration.add_record_failure(
            "bad train record", key="G2", kind="train"
        )

        with self.assertRaises(BatchAbortedError) as raised:
            validate_batch(report)

        self.assertIn("车次枚举记录失败率", str(raised.exception))

    def test_request_failure_is_fatal_even_with_valid_records(self):
        report = self.make_report()
        report.station_enumeration.add_request_success()
        report.station_enumeration.add_record_success(10)
        report.station_enumeration.add_request_failure(
            "station source unavailable"
        )

        with self.assertRaises(BatchAbortedError) as raised:
            validate_station_stage(report)

        self.assertIn("station source unavailable", str(raised.exception))

    def test_failure_keys_exclude_skipped_records(self):
        report = BatchReport()
        failed_train = TrainModel()
        failed_train.code = "G1"
        failed_train.number = "G1"
        failed_station = StationModel()
        failed_station.telecode = "AAA"
        failed_station.name = "A"
        skipped_train = TrainModel()
        skipped_train.code = "G2"
        skipped_train.number = "G2"

        report.record("train", failed_train, RuntimeError("boom"))
        report.record("station", failed_station, RuntimeError("boom"))
        report.record("train", skipped_train, SkipRecord("skip"))

        keys = report.carry_forward_keys()
        self.assertIn("G1", keys["trains"])
        self.assertNotIn("G2", keys["trains"])
        self.assertIn("AAA", keys["stations"])
        self.assertEqual(report.train_failed, 1)
        self.assertEqual(report.train_skipped, 1)
        self.assertEqual(report.station_failed, 1)


if __name__ == "__main__":
    unittest.main()
