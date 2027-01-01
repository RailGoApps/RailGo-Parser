import copy


class StationModel(object):
    def __init__(self):
        self.bureau = ""
        self.belong = ""
        self.name = ""
        self.tmism = "未知"
        self.tmismAlias = []
        self.level = "未知"
        self.telecode = ""
        self.telecodeAlias = []
        self.pinyin = ""
        self.pinyinTriple = ""
        self.lines = []
        self.type = []  # 货 客 高 行 运
        self.province = ""
        self.city = ""
        self.trainList = []
        self.sameCityStationList = []

    def toJson(self):
        return {
            "name": self.name,
            "tmism": self.tmism,
            "tmismAlias": self.tmismAlias,
            "level": self.level,
            "telecode": self.telecode,
            "telecodeAlias": self.telecodeAlias,
            "pinyin": self.pinyin,
            "pinyinTriple": self.pinyinTriple,
            "bureau": self.bureau,
            "belong": self.belong,
            "province": self.province,
            "city": self.city,
            "sameCityStationList": self.sameCityStationList,
            "lines": self.lines,
            "type": self.type,
            "trainList": self.trainList
        }

    @classmethod
    def fromJson(cls, json_data):
        station = cls()
        
        field_mapping = {
            "name": "name",
            "tmism": "tmism",
            "tmismAlias": "tmismAlias",
            "level": "level",
            "telecode": "telecode",
            "telecodeAlias": "telecodeAlias",
            "pinyin": "pinyin",
            "pinyinTriple": "pinyinTriple",
            "bureau": "bureau",
            "belong": "belong",
            "province": "province",
            "city": "city",
            "sameCityStationList": "sameCityStationList",
            "lines": "lines",
            "type": "type",
            "trainList": "trainList"
        }
        
        for json_key, attr_name in field_mapping.items():
            if json_key in json_data:
                setattr(station, attr_name, copy.deepcopy(json_data[json_key]))
        
        return station

    def __hash__(self):
        return hash(self.tmism+self.telecode)

    def __eq__(self, other):
        if isinstance(other, self.__class__):
            return self.tmism + self.telecode == other.tmism+other.telecode
        return False
