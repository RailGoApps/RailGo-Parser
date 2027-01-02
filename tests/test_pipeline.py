import unittest
from unittest import mock

from railgo.parser import pipe
from railgo.parser.models.station import StationModel
from railgo.parser.models.train import TrainModel


class PipelineRegistryTests(unittest.TestCase):
    def test_processors_and_exporters_are_callables(self):
        registries = (
            pipe.PIPE_TRAIN_PROCESSORS,
            pipe.PIPE_STATION_PROCESSORS,
            pipe.PIPE_TRAIN_EXPORTERS,
            pipe.PIPE_STATION_EXPORTERS,
        )
        for registry in registries:
            self.assertTrue(registry)
            for item in registry:
                self.assertTrue(callable(item))

    def test_train_calls_processor_and_exporter_directly(self):
        calls = []
        train = TrainModel()
        train.number = "G1"
        train.code = "G1"

        def processor(inst):
            calls.append(("processor", inst.code))
            return inst

        def exporter(inst):
            calls.append(("exporter", inst.code))

        with mock.patch.object(pipe, "PIPE_TRAIN_PROCESSORS", [processor]), \
                mock.patch.object(pipe, "PIPE_TRAIN_EXPORTERS", [exporter]), \
                mock.patch.object(pipe.time, "sleep"):
            pipe.train(train, None)

        self.assertEqual(
            calls, [("processor", "G1"), ("exporter", "G1")]
        )

    def test_station_calls_processor_and_exporter_directly(self):
        calls = []
        item = StationModel()
        item.name = "测试站"
        item.telecode = "AAA"

        def processor(inst):
            calls.append(("processor", inst.telecode))
            return inst

        def exporter(inst):
            calls.append(("exporter", inst.telecode))

        with mock.patch.object(
                pipe, "PIPE_STATION_PROCESSORS", [processor]), \
                mock.patch.object(pipe, "PIPE_STATION_EXPORTERS", [exporter]), \
                mock.patch.object(pipe.time, "sleep"):
            pipe.station(item, None)

        self.assertEqual(
            calls, [("processor", "AAA"), ("exporter", "AAA")]
        )


if __name__ == "__main__":
    unittest.main()
