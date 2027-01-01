import copy


class TrainModel(object):
    '''客运列车数据结构'''

    def __init__(self):
        self.number = ""
        self.numberFull = []
        self.numberKind = ""
        self.code = ""
        self.type = ""
        self.diagramType = ""

        self.bureau = ""
        self.bureauName = ""
        self.runner = ""
        self.carOwner = ""
        self.car = ""

        self.diagram = []
        self.timetable = []
        self.spend = 0
        self.rundays = []
        self.route = []

        self.isFuxing = False
        self.isReconnection = False

        self._beginDay = ""
        self._dataBeginDay = ""

    def toJson(self):
        return {
            "number": self.number,
            "numberFull": self.numberFull,
            "numberKind": self.numberKind,
            "code": self.code,
            "bureau": self.bureau,
            "bureauName": self.bureauName,
            "type": self.type,
            "diagramType": self.diagramType, 
            "diagram": self.diagram,
            "rundays": self.rundays,
            "route": self.route,
            "runner": self.runner,
            "carOwner": self.carOwner,
            "car": self.car,
            "timetable": self.timetable,
            "spend": self.spend,
            "isFuxing": self.isFuxing,
            "isReconnection": self.isReconnection
        }

    @classmethod
    def fromJson(cls, json_data):
        train = cls()
        field_mapping = {
            "number": "number",
            "numberFull": "numberFull",
            "numberKind": "numberKind",
            "code": "code",
            "type": "type",
            "diagramType": "diagramType",
            "bureau": "bureau",
            "bureauName": "bureauName",
            "runner": "runner",
            "carOwner": "carOwner",
            "car": "car",
            "diagram": "diagram",
            "timetable": "timetable",
            "spend": "spend",
            "rundays": "rundays",
            "route": "route",
            "isFuxing": "isFuxing",
            "isReconnection": "isReconnection"
        }
        
        for json_key, attr_name in field_mapping.items():
            if json_key in json_data:
                setattr(train, attr_name, copy.deepcopy(json_data[json_key]))

        return train

    def __hash__(self):
        '''根据TrainCode分辨列车，避免一车多号导致缺少信息'''
        return hash(self.code)

    def __eq__(self, other):
        if isinstance(other, self.__class__):
            return self.code == other.code
        return False
