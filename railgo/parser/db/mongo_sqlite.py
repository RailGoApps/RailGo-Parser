from railgo.parser.db.mongo_json import MongoJsonExporter
import sqlite3
import json

class MongoSQLiteExporter(MongoJsonExporter):
    def clear(self):
        super().clear()
        db = sqlite3.connect(self.export_location)
        cursor = db.cursor()
        cursor.execute("CREATE TABLE IF NOT EXISTS trains(code TEXT PRIMARY KEY NOT NULL, number TEXT NOT NULL,numberFull TEXT NOT NULL,numberKind TEXT NOT NULL,bureau TEXT,bureauName TEXT,type TEXT,diagramType TEXT,runner TEXT,car TEXT,carOwner TEXT,diagram TEXT,timetable TEXT NOT NULL,spend INT NOT NULL,rundays TEXT NOT NULL,route TEXT,isFuxing INT);")
        cursor.execute("CREATE TABLE IF NOT EXISTS stations(telecode TEXT PRIMARY KEY NOT NULL,telecodeAlias TEXT,pinyin TEXT NOT NULL,pinyinTriple TEXT NOT NULL,tmism TEXT,tmismAlias TEXT,name TEXT NOT NULL,level TEXT,bureau TEXT,belong TEXT,province TEXT,city TEXT,sameCityStations TEXT,lines TEXT,type TEXT,trainList TEXT);")
        db.commit()
        cursor.execute("DELETE FROM trains")
        cursor.execute("DELETE FROM stations")
        db.commit()
        db.close()

    def export(self):
        db = sqlite3.connect(self.export_location)
        cursor = db.cursor()
        for d in self.trainInfoList():
            try:
                cursor.execute("INSERT INTO trains (code, number, numberFull, numberKind, bureau, bureauName, type, diagramType, runner, car, carOwner, diagram, timetable, spend, rundays, route, isFuxing) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (d["code"], d["number"], self._serializeJSON(d["numberFull"]), d["numberKind"], d["bureau"], d["bureauName"], d["type"], d["diagramType"], d["runner"], d["car"], d["carOwner"], self._serializeJSON(d["diagram"]), self._serializeJSON(d["timetable"]), int(d["spend"]), self._serializeJSON(d["rundays"]), self._serializeJSON(d["route"]), int(d["isFuxing"])))
            except Exception as e:
                print(e)
        for d in self.stationInfoList():
            try:
                cursor.execute("INSERT INTO stations (telecode, telecodeAlias, pinyin, pinyinTriple, tmism, tmismAlias, name, level, bureau, belong, province, city, sameCityStations, lines, type, trainList) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                            (d["telecode"], self._serializeJSON(d["telecodeAlias"]), d["pinyin"], d["pinyinTriple"], d["tmism"], self._serializeJSON(d["tmismAlias"]), d["name"], d["level"], d["bureau"], d["belong"], d["province"], d["city"], self._serializeJSON(d["sameCityStationList"]), self._serializeJSON(d["lines"]), self._serializeJSON(d["type"]), self._serializeJSON(d["trainList"])))
            except Exception as e:
                print(e)
        db.commit()
        db.close()

    def _serializeJSON(self, obj):
        return json.dumps(obj, indent=None, separators=(",", ":"), ensure_ascii=False)
