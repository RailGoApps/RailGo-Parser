import unittest
from unittest import mock

from railgo.config import KY_BUREAU_CACHE, clearStationCaches
from railgo.parser.models.station import StationModel
from railgo.parser.parse import station


class FakeResponse(object):
    def __init__(self, payload):
        self.payload = payload

    def json(self):
        return self.payload


class BureauBackupTests(unittest.TestCase):
    def setUp(self):
        clearStationCaches()
        self.addCleanup(clearStationCaches)

    def make_station(self, telecode):
        item = StationModel()
        item.telecode = telecode
        item.type = ["客"]
        return item

    @mock.patch.object(station, "post")
    def test_bureau_list_is_fetched_once_per_batch(self, post):
        post.return_value = FakeResponse({
            "data": [
                {"station_telecode": "AAA", "bureau_code": "H"},
                {"station_telecode": "BBB", "bureau_code": "P"},
            ]
        })
        first = self.make_station("AAA")
        second = self.make_station("BBB")

        station.getKyBureauBackup(first)
        station.getKyBureauBackup(second)

        self.assertEqual(post.call_count, 1)
        self.assertTrue(KY_BUREAU_CACHE["attempted"])
        self.assertTrue(KY_BUREAU_CACHE["loaded"])
        self.assertEqual(first.bureau, "上局")
        self.assertEqual(second.bureau, "京局")

    @mock.patch.object(station, "post")
    def test_cache_is_reset_between_batches(self, post):
        post.return_value = FakeResponse({
            "data": [{"station_telecode": "AAA", "bureau_code": "H"}]
        })

        station.getKyBureauBackup(self.make_station("AAA"))
        clearStationCaches()
        station.getKyBureauBackup(self.make_station("AAA"))

        self.assertEqual(post.call_count, 2)

    @mock.patch.object(station, "post")
    def test_failed_bureau_list_is_not_requested_per_station(self, post):
        post.side_effect = RuntimeError("upstream unavailable")

        with mock.patch.object(station.LOGGER, "warning") as warning:
            first = station.getKyBureauBackup(self.make_station("AAA"))
            second = station.getKyBureauBackup(self.make_station("BBB"))

        self.assertEqual(post.call_count, 1)
        self.assertEqual(warning.call_count, 1)
        self.assertIn("本批路局备份不可用", warning.call_args[0][0])
        self.assertTrue(KY_BUREAU_CACHE["attempted"])
        self.assertFalse(KY_BUREAU_CACHE["loaded"])
        self.assertEqual(first.bureau, "")
        self.assertEqual(second.bureau, "")

if __name__ == "__main__":
    unittest.main()
