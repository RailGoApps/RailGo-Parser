import os
import tempfile
import unittest
from unittest import mock

from railgo.parser.db import mongo_json
from railgo.parser.db.mongo_json import MongoJsonExporter


class FakeCollection(object):
    def __init__(self, primary_key):
        self.primary_key = primary_key
        self.docs = {}
        self.insert_many_calls = []

    def insert_one(self, doc):
        self.docs[doc[self.primary_key]] = dict(doc)

    def insert_many(self, docs):
        docs = list(docs)
        self.insert_many_calls.append(docs)
        for doc in docs:
            self.docs[doc[self.primary_key]] = dict(doc)

    def find_one(self, query):
        for doc in self.docs.values():
            if self._matches(doc, query):
                return doc
        return None

    def find(self, query=None, projection=None):
        query = query or {}
        result = []
        for doc in self.docs.values():
            if not self._matches(doc, query):
                continue
            if projection:
                result.append({
                    key: doc[key] for key, include in projection.items()
                    if include and key in doc
                })
            else:
                result.append(dict(doc))
        return iter(result)

    def _matches(self, doc, query):
        for key, condition in query.items():
            if key == "$or":
                if not any(self._matches(doc, part) for part in condition):
                    return False
                continue
            actual = doc.get(key)
            if isinstance(condition, dict) and "$in" in condition:
                if isinstance(actual, list):
                    if not any(value in condition["$in"] for value in actual):
                        return False
                elif actual not in condition["$in"]:
                    return False
            elif actual != condition:
                return False
        return True


class FakeDatabase(object):
    def __init__(self):
        self.collections = {}

    def __getitem__(self, name):
        if name not in self.collections:
            primary_key = "code" if name.endswith("trains") else "telecode"
            self.collections[name] = FakeCollection(primary_key)
        return self.collections[name]


class FakeClient(object):
    def __init__(self):
        self.database = FakeDatabase()

    def __getitem__(self, name):
        return self.database

    def close(self):
        pass


class CarryForwardTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.client = FakeClient()
        self.db = self.client.database
        self.exporter = MongoJsonExporter(
            os.path.join(self.tempdir.name, "railgo.sqlite"),
            client=self.client,
        )

    def test_failed_keys_are_copied_and_marked(self):
        self.db["trains"].insert_one({
            "_id": "old-train", "code": "G1", "number": "G1"
        })
        self.db["stations"].insert_one({
            "_id": "old-station",
            "telecode": "AAA",
            "name": "A",
            "telecodeAlias": ["BBB"],
        })
        self.exporter.begin_batch()
        self.exporter.train_collection.insert_one({
            "code": "G2", "number": "G2"
        })
        self.exporter.station_collection.insert_one({
            "telecode": "CCC", "name": "C"
        })

        with mock.patch.object(mongo_json.LOGGER, "warning") as warning:
            result = self.exporter._carry_forward({
                "trains": {"G1"},
                "stations": {"BBB"},
            })

        self.assertEqual(result, {"trains": 1, "stations": 1})
        train = self.exporter.train_collection.find_one({"code": "G1"})
        station = self.exporter.station_collection.find_one({"telecode": "AAA"})
        self.assertIsNotNone(train)
        self.assertIsNotNone(station)
        self.assertNotIn("_id", train)
        self.assertNotIn("_id", station)
        self.assertIs(train["carriedForward"], True)
        self.assertIs(station["carriedForward"], True)
        self.assertRegex(train["sourceDate"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertEqual(train["sourceDate"], station["sourceDate"])
        self.assertNotIn("carriedForward", self.db["trains"].find_one({"code": "G1"}))
        self.assertNotIn(
            "carriedForward", self.db["stations"].find_one({"telecode": "AAA"})
        )
        self.assertEqual(warning.call_count, 1)
        self.assertIn("可能已过期", warning.call_args[0][0])
        self.assertIsNotNone(
            self.exporter.train_collection.find_one({"code": "G2"})
        )
        self.assertIsNotNone(
            self.exporter.station_collection.find_one({"telecode": "CCC"})
        )
        self.assertIsNotNone(self.db["trains"].find_one({"code": "G1"}))

    def test_existing_staging_record_is_not_overwritten(self):
        self.db["trains"].insert_one({"code": "G1", "number": "old"})
        self.exporter.begin_batch()
        self.exporter.train_collection.insert_one({
            "code": "G1", "number": "new"
        })

        result = self.exporter._carry_forward({
            "trains": {"G1"}, "stations": set()
        })

        self.assertEqual(result["trains"], 0)
        self.assertEqual(
            self.exporter.train_collection.find_one({"code": "G1"})["number"],
            "new",
        )
        self.assertEqual(self.exporter.train_collection.insert_many_calls, [])

    def test_multiple_records_use_one_bulk_insert_per_collection(self):
        for code in ("G1", "G2"):
            self.db["trains"].insert_one({"code": code, "number": code})
        for telecode in ("AAA", "BBB"):
            self.db["stations"].insert_one({
                "telecode": telecode, "name": telecode
            })
        self.exporter.begin_batch()

        result = self.exporter._carry_forward({
            "trains": {"G1", "G2"},
            "stations": {"AAA", "BBB"},
        })

        self.assertEqual(result, {"trains": 2, "stations": 2})
        self.assertEqual(
            len(self.exporter.train_collection.insert_many_calls), 1
        )
        self.assertEqual(
            len(self.exporter.station_collection.insert_many_calls), 1
        )
        self.assertEqual(
            len(self.exporter.train_collection.insert_many_calls[0]), 2
        )
        self.assertEqual(
            len(self.exporter.station_collection.insert_many_calls[0]), 2
        )

    def test_station_alias_conflicting_with_staging_alias_is_skipped(self):
        self.db["stations"].insert_one({
            "telecode": "AAA", "name": "A", "telecodeAlias": ["BBB"]
        })
        self.exporter.begin_batch()
        self.exporter.station_collection.insert_one({
            "telecode": "CCC", "name": "C", "telecodeAlias": ["AAA"]
        })

        result = self.exporter._carry_forward({
            "trains": set(), "stations": {"AAA"}
        })

        self.assertEqual(result["stations"], 0)
        self.assertIsNone(
            self.exporter.station_collection.find_one({"telecode": "AAA"})
        )
        self.assertEqual(self.exporter.station_collection.insert_many_calls, [])

    def test_station_alias_matching_staging_primary_is_skipped(self):
        self.db["stations"].insert_one({
            "telecode": "AAA", "name": "A", "telecodeAlias": ["BBB"]
        })
        self.exporter.begin_batch()
        self.exporter.station_collection.insert_one({
            "telecode": "BBB", "name": "B"
        })

        result = self.exporter._carry_forward({
            "trains": set(), "stations": {"BBB"}
        })

        self.assertEqual(result["stations"], 0)
        self.assertIsNone(
            self.exporter.station_collection.find_one({"telecode": "AAA"})
        )
        self.assertEqual(self.exporter.station_collection.insert_many_calls, [])

    def test_empty_carry_forward_is_noop(self):
        self.exporter.begin_batch()
        result = self.exporter._carry_forward({
            "trains": set(), "stations": set()
        })
        self.assertEqual(result, {"trains": 0, "stations": 0})
        self.assertEqual(self.exporter.train_collection.insert_many_calls, [])
        self.assertEqual(self.exporter.station_collection.insert_many_calls, [])


if __name__ == "__main__":
    unittest.main()
