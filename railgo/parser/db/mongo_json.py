from pymongo import MongoClient
import json
import logging
import os
import tempfile
import time
import uuid

from railgo.parser.db.base import ExporterBase
from railgo.parser.errors import ExportError

LOGGER = logging.getLogger("Parser")


class MongoJsonExporter(ExporterBase):
    '''使用 MongoDB 暂存数据并导出为 JSON 文件'''

    COLLECTION_NAMES = ("trains", "stations")

    def __init__(self, location, client=None, database="railgo_parser"):
        self.client = client if client is not None else MongoClient("127.0.0.1", 27017)
        self.db = self.client[database]
        self.export_location = location
        self._batch_active = False
        self._staging_names = None
        self._run_id = None
        self._temp_export = None
        self._reset_active_collections()
        os.makedirs(os.path.dirname(location) or ".", exist_ok=True)

    def _reset_active_collections(self):
        self.train_collection = self.db["trains"]
        self.station_collection = self.db["stations"]

    def begin_batch(self):
        '''开启新的暂存批次，不修改生产数据。'''
        if self._batch_active:
            return
        self._run_id = "{}_{}".format(
            time.strftime("%Y%m%d%H%M%S"), uuid.uuid4().hex[:8])
        self._staging_names = {
            name: "__staging_{}_{}".format(self._run_id, name)
            for name in self.COLLECTION_NAMES
        }
        self.train_collection = self.db[self._staging_names["trains"]]
        self.station_collection = self.db[self._staging_names["stations"]]
        self._batch_active = True

    def _ensure_batch(self):
        if not self._batch_active:
            self.begin_batch()

    def abort_batch(self):
        '''丢弃当前暂存批次。'''
        if not self._batch_active:
            return
        for name in (self._staging_names or {}).values():
            try:
                self.db[name].drop()
            except Exception:
                LOGGER.warning("清理暂存集合失败: %s", name, exc_info=True)
        if self._temp_export and os.path.exists(self._temp_export):
            try:
                os.remove(self._temp_export)
            except OSError:
                LOGGER.warning("清理临时导出文件失败: %s",
                               self._temp_export, exc_info=True)
        self._finish_batch()

    def _finish_batch(self):
        self._batch_active = False
        self._staging_names = None
        self._run_id = None
        self._temp_export = None
        self._reset_active_collections()

    def exportTrainInfo(self, train):
        self._ensure_batch()
        if not isinstance(train, dict):
            d = train.toJson()
        else:
            d = train
        if not d:
            return
        d.pop("_id", None)
        self.train_collection.update_one(
            {'number': d["number"]},
            {'$set': d},
            upsert=True
        )

    def exportStationInfo(self, station):
        self._ensure_batch()
        if station is None:
            return
        if not isinstance(station, dict):
            d = station.toJson()
        else:
            d = station
        if not d:
            return
        d.pop("_id", None)
        self.station_collection.update_one(
            {'telecode': d["telecode"]},
            {'$set': d},
            upsert=True
        )

    def updateStationInfo(self, station, change, ats=False, pull=None):
        self._ensure_batch()
        query = {
            '$or': [
                {'telecode': station},
                {'telecodeAlias': station}
            ]
        }
        if pull:
            self.station_collection.update_one(query, {'$pull': pull})
        if change:
            operator = '$addToSet' if ats else '$set'
            self.station_collection.update_one(query, {operator: change})

    def getTrain(self, number):
        return self.train_collection.find_one({'number': number})

    def getStation(self, telecode):
        return self.station_collection.find_one({
            '$or': [
                {'telecode': telecode},
                {'telecodeAlias': telecode}
            ]
        })

    def removeStation(self, telecode):
        self.station_collection.delete_one({'telecode': telecode})

    def getStationName(self, name):
        return self.station_collection.find_one({'name': name})

    def trainInfoList(self):
        return list(self.train_collection.find())

    def stationInfoList(self):
        return list(self.station_collection.find())

    def _make_temp_path(self):
        directory = os.path.dirname(self.export_location) or "."
        os.makedirs(directory, exist_ok=True)
        fd, path = tempfile.mkstemp(
            prefix=os.path.basename(self.export_location) + ".",
            suffix=".tmp",
            dir=directory
        )
        os.close(fd)
        return path

    def _build_export_artifact(self, temp_path):
        td = self.clearObjectID(self.train_collection.find())
        ts = self.clearObjectID(self.station_collection.find())
        it = {}
        ia = {}
        for x in range(0, len(td)):
            item = td[x]
            for i in item["numberFull"]:
                it[i] = x

        for x in range(0, len(ts)):
            item = ts[x]
            ia[item["telecode"]] = x

        with open(temp_path, 'w', encoding='utf-8') as f:
            json.dump({
                'trains': td,
                'stations': ts,
                '_index_trains': it,
                '_index_stations': ia
            }, f, ensure_ascii=False)
        return {"trains": len(td), "stations": len(ts)}

    def _validate_export_artifact(self, temp_path, counts):
        return None

    def export(self):
        '''生成导出文件并原子替换目标文件。'''
        if not self._batch_active:
            raise ExportError("没有进行中的批次可导出")
        temp_path = self._make_temp_path()
        self._temp_export = temp_path
        try:
            counts = self._build_export_artifact(temp_path)
            self._validate_export_artifact(temp_path, counts)
            os.replace(temp_path, self.export_location)
            self._temp_export = None
            return counts
        except BaseException:
            if os.path.exists(temp_path):
                os.remove(temp_path)
            self._temp_export = None
            raise

    def _promote_staging(self):
        '''用暂存集合替换生产集合，失败时还原。'''
        existing = set(self.db.list_collection_names())
        for name in self.COLLECTION_NAMES:
            staging_name = self._staging_names[name]
            if staging_name not in existing:
                raise ExportError("暂存集合不存在，无法发布: {}".format(staging_name))

        backups = {}
        promoted = []
        try:
            for name in self.COLLECTION_NAMES:
                if name in existing:
                    backup_name = "__backup_{}_{}".format(self._run_id, name)
                    self.db[name].rename(backup_name)
                    backups[name] = backup_name
                self.db[self._staging_names[name]].rename(name)
                promoted.append(name)
            return backups, promoted
        except BaseException:
            self._rollback_promotion(promoted, backups)
            raise

    def _rollback_promotion(self, promoted, backups):
        for name in reversed(promoted):
            try:
                self.db[name].drop()
            except Exception:
                LOGGER.warning("回滚发布时删除新集合失败: %s", name, exc_info=True)
        for name, backup_name in backups.items():
            try:
                self.db[backup_name].rename(name, dropTarget=True)
            except Exception:
                LOGGER.warning("回滚发布时恢复备份失败: %s", name, exc_info=True)

    def _drop_backups(self, backups):
        for backup_name in backups.values():
            try:
                self.db[backup_name].drop()
            except Exception:
                LOGGER.warning("清理发布备份失败: %s", backup_name, exc_info=True)

    def _validate_staging_collections(self):
        for name in self.COLLECTION_NAMES:
            staging_name = self._staging_names[name]
            if staging_name not in set(self.db.list_collection_names()):
                raise ExportError("暂存集合不存在: {}".format(staging_name))

    def publish_batch(self):
        '''发布当前批次。'''
        if not self._batch_active:
            raise ExportError("没有进行中的批次可发布")

        self._stationFinal()
        self._validate_staging_collections()
        temp_path = self._make_temp_path()
        self._temp_export = temp_path
        backups = {}
        promoted = []
        try:
            counts = self._build_export_artifact(temp_path)
            self._validate_export_artifact(temp_path, counts)
            backups, promoted = self._promote_staging()
            os.replace(temp_path, self.export_location)
            self._temp_export = None
            self._drop_backups(backups)
            self._finish_batch()
            return counts
        except BaseException:
            if promoted:
                self._rollback_promotion(promoted, backups)
            if os.path.exists(temp_path):
                try:
                    os.remove(temp_path)
                except OSError:
                    LOGGER.warning("清理临时导出文件失败: %s",
                                   temp_path, exc_info=True)
            self._temp_export = None
            raise

    def clearObjectID(self, iterator):
        l = []
        for x in iterator:
            x.pop("_id", None)
            l.append(x)
        return l

    def _stationFinal(self):
        pipeline = [
            {"$group": {"_id": "$name", "docs": {"$push": "$$ROOT"}}},
            {"$match": {"$expr": {"$gt": [{"$size": "$docs"}, 1]}}}
        ]
        for group in self.station_collection.aggregate(pipeline, allowDiskUse=True):
            docs = group["docs"]

            main = None
            for d in docs:
                tele = d.get("telecode", "")
                typ = d.get("type", [])
                if "客" in typ or not tele.endswith("I"):
                    main = d
                    break
            if main is None:
                main = docs[0]
                others = docs[1:]
            else:
                others = [d for d in docs if d["_id"] != main["_id"]]

            tele_aliases = set(main.get("telecodeAlias", []))
            tmism_aliases = set(main.get("tmismAlias", []))
            merged_type = main.get("type", [])[:]
            merged_trainList = main.get("trainList", [])

            for d in others:
                if d.get("telecode"):
                    tele_aliases.add(d["telecode"])
                tm = d.get("tmism")
                if tm and tm != "未知":
                    tmism_aliases.add(tm)
                for t in d.get("type", []):
                    if t not in merged_type:
                        merged_type.append(t)
                merged_trainList += d.get("trainList", [])

            update = {}
            new_tele = list(tele_aliases)
            if set(new_tele) != set(main.get("telecodeAlias", [])):
                update["telecodeAlias"] = new_tele
            new_tmism = list(tmism_aliases)
            if set(new_tmism) != set(main.get("tmismAlias", [])):
                update["tmismAlias"] = new_tmism
            if set(merged_type) != set(main.get("type", [])):
                update["type"] = merged_type
            update["trainList"] = merged_trainList

            if update:
                self.station_collection.update_one({"_id": main["_id"]}, {"$set": update})

            if others:
                self.station_collection.delete_many({"_id": {"$in": [d["_id"] for d in others]}})

    def close(self):
        if self._batch_active:
            try:
                self.abort_batch()
            except Exception:
                LOGGER.warning("关闭导出器时丢弃暂存批次失败", exc_info=True)
        self.client.close()
