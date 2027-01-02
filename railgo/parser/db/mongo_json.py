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


def _as_list(value):
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return list(value)


def _unique_values(*lists):
    result = []
    for values in lists:
        for value in _as_list(values):
            if value not in result:
                result.append(value)
    return result


def _station_identities(doc):
    '''返回车站主键与别名组成的标识集合。'''
    identities = set()
    telecode = doc.get("telecode")
    if telecode:
        identities.add(str(telecode))
    for alias in _as_list(doc.get("telecodeAlias")):
        if alias:
            identities.add(str(alias))
    return identities


def _is_blank(value, unknown=False):
    if value is None:
        return True
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return True
        if unknown and text == "未知":
            return True
    return False


def _station_priority(doc):
    telecode = str(doc.get("telecode", ""))
    types = doc.get("type") or []
    filled = sum(
        1 for key, value in doc.items()
        if key != "_id" and value not in (None, "", [], {})
    )
    return (
        0 if not telecode.endswith("I") else 1,
        0 if "客" in types else 1,
        -filled,
        telecode,
    )


def _stations_linked(a, b):
    if a.get("_id") == b.get("_id"):
        return False
    tele_a = str(a.get("telecode", ""))
    tele_b = str(b.get("telecode", ""))
    if tele_b and tele_b in {
        str(value) for value in _as_list(a.get("telecodeAlias"))
    }:
        return True
    if tele_a and tele_a in {
        str(value) for value in _as_list(b.get("telecodeAlias"))
    }:
        return True
    tm_a = a.get("tmism")
    tm_b = b.get("tmism")
    if not _is_blank(tm_a, unknown=True) and not _is_blank(tm_b, unknown=True):
        if str(tm_a) == str(tm_b):
            return True
    if not _is_blank(tm_b, unknown=True) and str(tm_b) in {
        str(value) for value in _as_list(a.get("tmismAlias"))
    }:
        return True
    if not _is_blank(tm_a, unknown=True) and str(tm_a) in {
        str(value) for value in _as_list(b.get("tmismAlias"))
    }:
        return True
    return False


def _merge_station_docs(main, others):
    update = {}
    for field in ("telecodeAlias", "tmismAlias", "type", "trainList",
                  "lines", "sameCityStationList"):
        update[field] = _unique_values(
            main.get(field), *[doc.get(field) for doc in others]
        )

    telecode = main.get("telecode")
    aliases = [value for value in update["telecodeAlias"]
               if value != telecode]
    for doc in others:
        other_telecode = doc.get("telecode")
        if (other_telecode and other_telecode != telecode
                and other_telecode not in aliases):
            aliases.append(other_telecode)
    update["telecodeAlias"] = aliases

    tmism_aliases = list(update["tmismAlias"])
    for doc in others:
        tmism = doc.get("tmism")
        if (not _is_blank(tmism, unknown=True)
                and tmism not in tmism_aliases):
            tmism_aliases.append(tmism)

    for field in ("tmism", "pinyin", "pinyinTriple", "level",
                  "bureau", "belong", "province", "city"):
        unknown = field in ("tmism", "level")
        if not _is_blank(main.get(field), unknown=unknown):
            continue
        for doc in others:
            value = doc.get(field)
            if _is_blank(value, unknown=unknown):
                continue
            update[field] = value
            if field == "tmism":
                tmism_aliases = [
                    item for item in tmism_aliases
                    if str(item) != str(value)
                ]
            break

    tmism = main.get("tmism")
    if not _is_blank(tmism, unknown=True):
        tmism_aliases = [
            item for item in tmism_aliases if str(item) != str(tmism)
        ]
    update["tmismAlias"] = tmism_aliases
    return update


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
            {'code': d["code"]},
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

    def _carry_forward(self, carry_forward):
        '''把上一版中失败键对应的记录复制到当前暂存集合。'''
        result = {"trains": 0, "stations": 0}
        if not carry_forward:
            return result

        source_date = time.strftime("%Y-%m-%d")
        train_keys = sorted({
            str(key) for key in (carry_forward.get("trains") or []) if key
        })
        if train_keys:
            source = self.db["trains"]
            existing_train_codes = {
                doc.get("code") for doc in self.train_collection.find(
                    {"code": {"$in": train_keys}}, {"code": 1}
                ) if doc.get("code")
            }
            new_train_docs = []
            for doc in source.find({"code": {"$in": train_keys}}):
                code = doc.get("code")
                if not code or code in existing_train_codes:
                    continue
                doc = dict(doc)
                doc.pop("_id", None)
                doc["carriedForward"] = True
                doc["sourceDate"] = source_date
                new_train_docs.append(doc)
                existing_train_codes.add(code)
            if new_train_docs:
                self.train_collection.insert_many(new_train_docs)
                result["trains"] = len(new_train_docs)

        station_keys = sorted({
            str(key) for key in (carry_forward.get("stations") or []) if key
        })
        if station_keys:
            source = self.db["stations"]
            query = {
                "$or": [
                    {"telecode": {"$in": station_keys}},
                    {"telecodeAlias": {"$in": station_keys}},
                ]
            }
            station_docs = list(source.find(query))
            existing_station_identities = set()
            if station_docs:
                for doc in self.station_collection.find(
                        {}, {"telecode": 1, "telecodeAlias": 1}):
                    existing_station_identities.update(_station_identities(doc))
            new_station_docs = []
            for doc in station_docs:
                identities = _station_identities(doc)
                if not identities or identities & existing_station_identities:
                    continue
                doc = dict(doc)
                doc.pop("_id", None)
                doc["carriedForward"] = True
                doc["sourceDate"] = source_date
                new_station_docs.append(doc)
                existing_station_identities.update(identities)
            if new_station_docs:
                self.station_collection.insert_many(new_station_docs)
                result["stations"] = len(new_station_docs)

        if result["trains"] or result["stations"]:
            LOGGER.warning(
                "已从上版快照回填 %d 个车次、%d 个车站（sourceDate=%s）；"
                "这些记录是回填数据，可能已过期",
                result["trains"], result["stations"], source_date,
            )
        return result

    def publish_batch(self, carry_forward=None):
        '''发布当前批次；失败记录可用上一版快照回填。'''
        if not self._batch_active:
            raise ExportError("没有进行中的批次可发布")

        self._validate_staging_collections()
        carried = self._carry_forward(carry_forward)
        self._stationFinal()
        temp_path = self._make_temp_path()
        self._temp_export = temp_path
        backups = {}
        promoted = []
        try:
            counts = self._build_export_artifact(temp_path)
            self._validate_export_artifact(temp_path, counts)
            counts["carried_forward"] = carried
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
            parent = list(range(len(docs)))

            def find(index):
                while parent[index] != index:
                    parent[index] = parent[parent[index]]
                    index = parent[index]
                return index

            def union(left, right):
                root_left = find(left)
                root_right = find(right)
                if root_left != root_right:
                    parent[root_right] = root_left

            for i in range(len(docs)):
                for j in range(i + 1, len(docs)):
                    if _stations_linked(docs[i], docs[j]):
                        union(i, j)

            non_i = [
                i for i, doc in enumerate(docs)
                if not str(doc.get("telecode", "")).endswith("I")
            ]
            if len(non_i) == 1:
                for i, doc in enumerate(docs):
                    if str(doc.get("telecode", "")).endswith("I"):
                        union(non_i[0], i)

            components = {}
            for index in range(len(docs)):
                components.setdefault(find(index), []).append(index)

            if len(components) > 1:
                LOGGER.warning(
                    "同名车站缺少明确关联，保留不合并: %s (%s)",
                    group.get("_id"),
                    ", ".join(str(doc.get("telecode", "")) for doc in docs),
                )

            for indexes in components.values():
                if len(indexes) < 2:
                    continue
                main_index = min(
                    indexes, key=lambda i: _station_priority(docs[i])
                )
                main = docs[main_index]
                others = [docs[i] for i in indexes if i != main_index]
                update = _merge_station_docs(main, others)
                self.station_collection.update_one(
                    {"_id": main["_id"]}, {"$set": update}
                )
                self.station_collection.delete_many(
                    {"_id": {"$in": [doc["_id"] for doc in others]}}
                )

    def close(self):
        if self._batch_active:
            try:
                self.abort_batch()
            except Exception:
                LOGGER.warning("关闭导出器时丢弃暂存批次失败", exc_info=True)
        self.client.close()
