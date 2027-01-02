from abc import ABC, abstractmethod


class ExporterBase(ABC):
    @abstractmethod
    def begin_batch(self):
        raise NotImplementedError

    @abstractmethod
    def publish_batch(self, carry_forward=None):
        raise NotImplementedError

    @abstractmethod
    def abort_batch(self):
        raise NotImplementedError

    @abstractmethod
    def exportTrainInfo(self, train):
        raise NotImplementedError

    @abstractmethod
    def exportStationInfo(self, station):
        raise NotImplementedError

    @abstractmethod
    def updateStationInfo(self, station, change, ats=False, pull=None):
        raise NotImplementedError

    @abstractmethod
    def getTrain(self, number):
        raise NotImplementedError

    @abstractmethod
    def getStation(self, name):
        raise NotImplementedError

    @abstractmethod
    def trainInfoList(self):
        raise NotImplementedError

    @abstractmethod
    def stationInfoList(self):
        raise NotImplementedError

    @abstractmethod
    def export(self):
        raise NotImplementedError

    @abstractmethod
    def close(self):
        raise NotImplementedError
