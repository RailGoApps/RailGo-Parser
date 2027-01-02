import unittest

from railgo.parser.models.station import StationModel
from railgo.parser.models.train import TrainModel


class TrainModelTest(unittest.TestCase):
    def test_mutable_fields_are_not_shared_between_instances(self):
        first = TrainModel()
        second = TrainModel()

        for field in ("numberFull", "diagram", "timetable", "rundays", "route"):
            self.assertIsNot(getattr(first, field), getattr(second, field), field)

        first.timetable.append({"station": "A"})
        self.assertEqual(second.timetable, [])


class StationModelTest(unittest.TestCase):
    def test_mutable_fields_are_not_shared_between_instances(self):
        first = StationModel()
        second = StationModel()

        for field in (
            "tmismAlias",
            "telecodeAlias",
            "lines",
            "type",
            "trainList",
            "sameCityStationList",
        ):
            self.assertIsNot(getattr(first, field), getattr(second, field), field)

        first.type.append("客")
        self.assertEqual(second.type, [])


if __name__ == "__main__":
    unittest.main()
