from railgo.parser.db.mongo_json import MongoJsonExporter
from railgo.parser.errors import ExportError
import json
import sqlite3


class MongoSQLiteExporter(MongoJsonExporter):
    '''从 MongoDB 暂存集合生成 SQLite 文件，成功后原子替换目标文件。'''

    def _create_tables(self, cursor):
        cursor.execute(
            "CREATE TABLE IF NOT EXISTS trains("
            "code TEXT PRIMARY KEY NOT NULL, number TEXT NOT NULL,"
            "numberFull TEXT NOT NULL,numberKind TEXT NOT NULL,bureau TEXT,"
            "bureauName TEXT,type TEXT,diagramType TEXT,runner TEXT,car TEXT,"
            "carOwner TEXT,diagram TEXT,timetable TEXT NOT NULL,"
            "spend INT NOT NULL,rundays TEXT NOT NULL,route TEXT,"
            "isFuxing INT,isReconnection INT);"
        )
        cursor.execute(
            "CREATE TABLE IF NOT EXISTS stations("
            "telecode TEXT PRIMARY KEY NOT NULL,telecodeAlias TEXT,"
            "pinyin TEXT NOT NULL,pinyinTriple TEXT NOT NULL,tmism TEXT,"
            "tmismAlias TEXT,name TEXT NOT NULL,level TEXT,bureau TEXT,"
            "belong TEXT,province TEXT,city TEXT,sameCityStations TEXT,"
            "lines TEXT,type TEXT,trainList TEXT);"
        )

    def _build_export_artifact(self, temp_path):
        trains = list(self.trainInfoList())
        stations = list(self.stationInfoList())
        db = sqlite3.connect(temp_path)
        try:
            cursor = db.cursor()
            self._create_tables(cursor)
            errors = []

            for d in trains:
                try:
                    cursor.execute(
                        "INSERT INTO trains (code, number, numberFull, numberKind, "
                        "bureau, bureauName, type, diagramType, runner, car, carOwner, "
                        "diagram, timetable, spend, rundays, route, isFuxing, "
                        "isReconnection) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (
                            d["code"], d["number"],
                            self._serializeJSON(d["numberFull"]), d["numberKind"],
                            d["bureau"], d["bureauName"], d["type"],
                            d["diagramType"], d["runner"], d["car"],
                            d["carOwner"], self._serializeJSON(d["diagram"]),
                            self._serializeJSON(d["timetable"]), int(d["spend"]),
                            self._serializeJSON(d["rundays"]),
                            self._serializeJSON(d["route"]),
                            int(d.get("isFuxing", False)),
                            int(d.get("isReconnection", False))
                        )
                    )
                except Exception as e:
                    errors.append("车次 {}: {}".format(d.get("code", "?"), e))

            for d in stations:
                try:
                    cursor.execute(
                        "INSERT INTO stations (telecode, telecodeAlias, pinyin, "
                        "pinyinTriple, tmism, tmismAlias, name, level, bureau, "
                        "belong, province, city, sameCityStations, lines, type, "
                        "trainList) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (
                            d["telecode"],
                            self._serializeJSON(d["telecodeAlias"]),
                            d["pinyin"], d["pinyinTriple"], d["tmism"],
                            self._serializeJSON(d["tmismAlias"]), d["name"],
                            d["level"], d["bureau"], d["belong"],
                            d["province"], d["city"],
                            self._serializeJSON(d["sameCityStationList"]),
                            self._serializeJSON(d["lines"]),
                            self._serializeJSON(d["type"]),
                            self._serializeJSON(d["trainList"])
                        )
                    )
                except Exception as e:
                    errors.append("车站 {}: {}".format(d.get("telecode", "?"), e))

            if errors:
                raise ExportError(
                    "导出失败 {} 行，首条错误: {}".format(len(errors), errors[0])
                )
            db.commit()
            return {"trains": len(trains), "stations": len(stations)}
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def _validate_export_artifact(self, temp_path, counts):
        db = sqlite3.connect(temp_path)
        try:
            train_count = db.execute("SELECT COUNT(*) FROM trains").fetchone()[0]
            station_count = db.execute("SELECT COUNT(*) FROM stations").fetchone()[0]
            if train_count != counts["trains"]:
                raise ExportError(
                    "车次行数不一致: 期望 {}，实际 {}".format(
                        counts["trains"], train_count)
                )
            if station_count != counts["stations"]:
                raise ExportError(
                    "车站行数不一致: 期望 {}，实际 {}".format(
                        counts["stations"], station_count)
                )
            integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
            if integrity != "ok":
                raise ExportError("SQLite 完整性检查失败: {}".format(integrity))
        finally:
            db.close()

    def _serializeJSON(self, obj):
        return json.dumps(obj, indent=None, separators=(",", ":"), ensure_ascii=False)
