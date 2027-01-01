'''车站核心抓取'''
from railgo.parser.utils.client_web import *
from railgo.parser.models.station import *
from railgo.parser.utils.datafixer import *
from railgo.config import *

import jionlp
import time
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad
import base64
import re


def getKYFWList(failures=None):
    '''12306车站汇总'''
    try:
        req = get("https://kyfw.12306.cn/otn/resources/js/framework/station_name.js")
        stl = req.text.split("=")[-1].strip("'")
        records = stl[1:].split("@") if stl else []
    except Exception as e:
        LOGGER.exception("12306 车站列表获取失败")
        if failures is not None:
            failures.append("12306 车站列表: {}".format(e))
        return

    for x in records:
        try:
            r = x.split("|")
            if len(r) < 9:
                raise ValueError("12306 车站记录字段不足: {!r}".format(x[:80]))
            i = StationModel()
            i.type = ["客"]
            i.name = r[1]
            i.pinyin = r[3].capitalize()
            i.pinyinTriple = r[0].upper()
            i.telecode = r[2]

            if r[8] == "":
                loc = jionlp.parse_location(r[7])
                i.province = loc["province"]
                i.city = loc["city"]
                if i.city is None:
                    i.city = loc["county"]  # 省直辖县
            else:  # 外国
                if len(r) < 10:
                    raise ValueError("外国车站记录字段不足: {!r}".format(x[:80]))
                i.province = r[9]
                i.city = r[7].replace(i.province, "")

            if i.telecode in STATION_95572_TMISM_CACHE:
                i.tmism = STATION_95572_TMISM_CACHE[i.telecode]
            yield i
        except Exception as e:
            LOGGER.exception("解析 12306 车站记录失败")
            if failures is not None:
                failures.append("12306 车站记录: {}".format(e))


def getHYFWList(failures=None):
    '''95306车站列表'''
    try:
        req = post("https://ec.95306.cn/api/zd/vizm/queryZmBrief",
                   json={"q": "", "limit": 99999}, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36 Edg/142.0.0.0"})
        data = req.json()["data"]
        if not isinstance(data, list):
            raise ValueError("95306 车站列表格式异常")
    except Exception as e:
        LOGGER.exception("95306 车站列表获取失败")
        if failures is not None:
            failures.append("95306 车站列表: {}".format(e))
        return

    for x in data:
        try:
            i = StationModel()
            i.type = ["货"]
            i.name = re.sub(r"\(*境\)*", "", x["hzzm"])
            i.telecode = x["dbm"]
            i.tmism = x["tmism"]
            i.bureau = BUREAU_SGCODE[x["ljjc"]]
            i.pinyin, i.pinyinTriple = stationPinyin(i.name, x["pym"])
            belong = x.get("hyzdmc")
            if isinstance(belong, str):
                i.belong = normalizeStationBelong(belong)
            yield i
        except Exception as e:
            LOGGER.exception("解析 95306 车站记录失败")
            if failures is not None:
                failures.append("95306 车站记录: {}".format(e))


def getDetailedFreightInfo(inst):
    if "货" not in inst.type:
        return inst

    req = post("https://ec.95306.cn/api/zx/czmpxx/queryByTimism",
               json={"fztmism": str(inst.tmism)}, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36 Edg/142.0.0.0", "Cookies": "SESSION=NjE4M2M0ZWEtMTkzZi00MzY2LWEwNWMtZGM4ZWRiZTQ1NzQ4; __jsluid_s=4eb7daa0ece1d593195f37a77cd3f8d2"})
    try:
        d = req.json()["data"]

        loc = jionlp.parse_location(d["jbxxList"][3]["vlaue"])
        inst.province = loc["province"]
        inst.city = loc["city"]
        if inst.city == None:
            inst.city = loc["county"]  # 省直辖县

        if d["jbxxList"][6]["vlaue"] != "是":
            inst.type.remove("货")
            inst.type.append("通")
        if d["jbxxList"][7]["vlaue"] == "是":
            inst.type.append("快")
        if d["jbxxList"][8]["vlaue"] == "是":
            inst.type.append("行")
        return inst
    except Exception as e:
        LOGGER.exception(e)
        return inst

def getLevel(inst):
    if "货" not in inst.type and "通" not in inst.type:
        return inst
    try:
        buffer = base64.b64encode(AES.new(HYFW_GIS_KEY, AES.MODE_CBC, HYFW_GIS_IV).encrypt(
            pad(f'"{str(inst.tmism)}"'.encode("utf-8"), 16))).decode("utf-8")
        req = post("https://ec.95306.cn/gisServerIPMapServer/OneMapServer/rest/services/HY_CZ_ZTT_JM/Transfer/1/query",
                   headers={
                       "Referer": "https://ec.95306.cn/gis/inputSearchStationHyzy.html",
                       "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36 Edg/142.0.0.0"
                   }, data={
                       "where": f"TMISM='{buffer}'",
                       "OutFields": "*",
                       "f": "json"
                   })
        if req.json()["features"] != []:
            inst.level = req.json()["features"][0]["attributes"]["GRADE"]
            if inst.level == " " or inst.level == None or inst.level == "":
                inst.level = "未知"
        time.sleep(0.05)
        return inst
    except Exception as e:
        LOGGER.exception(e)
        return inst

def getSameCityStations(inst):
    try:
        req = post("https://www.12306.cn/index/otn/index12306/queryScSname", data={
            "station_telecode": restore_ky_telecode(inst.telecode)
        })
        ss = []
        if "data" in req.json():
            for x in req.json()["data"]:
                if x.split(",")[0] != restore_ky_telecode(inst.telecode) and " " not in x.split(",")[1]:
                    ss.append({
                        "stationTelecode": fix_ky_telecode(x.split(",")[0]),
                        "stationName": x.split(",")[1]
                    })
            inst.sameCityStationList = ss
        return inst
    except Exception as e:
        LOGGER.exception(e)
        return inst

def getKyBureauBackup(inst):
    if inst.bureau != "":
        return inst
    if "客" not in inst.type:
        return inst
    try:
        # WIP: 显然这里开销有点巨大了
        # 但是没办法，得节约内存
        req = post("https://www.12306.cn/index/otn/index12306/queryAllCacheSaleTime")
        for x in req.json()["data"]:
            if x["station_telecode"] == inst.telecode:
                inst.bureau = BUREAU_SHORT_CODE[x["bureau_code"]]
                return inst
    except Exception as e:
        LOGGER.exception(e)
        return inst

def get95572TmismList():
    try:
        req = post("https://www.kyxtpt.com/base/api/v1/travel-train-station/page",
                   headers={
                       "6zubypya": " WECHAT:a8eb392ac90149b294bdf5b1b1180277",
                       "deviceType": "WECHAT"
                   },
                   json={
                       "status": "ENABLE",
                       "pageSize": 999999999,
                       "currentPage": 1,
                       "telegraphCode": ""
                   })
        for x in req.json()["data"]["tableData"]:
            tmism = int(x["trainStationCode"])
            telecode = x["telegraphCode"]
            if tmism >= 90000: # 正确的 TMISM 不使用 9XXXX 号段
                continue
            STATION_95572_TMISM_CACHE[telecode] = tmism
        
        req = post("https://www.kyxtpt.com/base/api/v1/travel-train-station/page",
                   headers={
                       "6zubypya:WECHAT": "a8eb392ac90149b294bdf5b1b1180277",
                       "deviceType": "WECHAT"
                   },
                   json={
                       "status": "DISABLE",
                       "pageSize": 999999999,
                       "currentPage": 1,
                       "telegraphCode": ""
                   })
        for x in req.json()["data"]["tableData"]:
            tmism = int(x["trainStationCode"])
            telecode = x["telegraphCode"]
            if tmism >= 90000: # 正确的 TMISM 不使用 9XXXX 号段
                continue
            STATION_95572_TMISM_CACHE[telecode] = tmism
    except Exception as e:
        LOGGER.exception(e)

def _merge_station_info(current, incoming):
    '''把两个来源的同电报码车站合并到 current，保留非空字段。'''
    if current.name and incoming.name and current.name != incoming.name:
        current.level = "未知"
    if incoming.name:
        current.name = incoming.name
    if incoming.pinyin:
        current.pinyin = incoming.pinyin
    if incoming.pinyinTriple:
        current.pinyinTriple = incoming.pinyinTriple
    if incoming.tmism and incoming.tmism != "未知":
        current.tmism = incoming.tmism
    for field in ("bureau", "belong", "province", "city"):
        if not getattr(current, field) and getattr(incoming, field):
            setattr(current, field, getattr(incoming, field))
    for typ in incoming.type:
        if typ == "通" and "客" in incoming.type:
            continue
        if typ not in current.type:
            current.type.append(typ)
    if "客" in incoming.type and "通" in current.type:
        current.type.remove("通")


def stationTogether(failures=None):
    '''获取并合并车站列表；在内存中完成去重，不提前写入导出器。'''
    stations = {}
    for source in (getHYFWList, getKYFWList):
        for incoming in source(failures):
            incoming.telecode = fix_ky_telecode(incoming.telecode)  # 修复徐州东+雅周bug
            current = stations.get(incoming.telecode)
            if current is None:
                stations[incoming.telecode] = incoming
            else:
                _merge_station_info(current, incoming)
    return list(stations.values())
# 对接接口


def normalizeStationBelong(belong):
    '''统一车务段名称写法。'''
    belong = belong.replace("车站", "站")
    if belong in STATION_CWD_SPECIAL_MAP:
        belong = STATION_CWD_SPECIAL_MAP[belong]
    elif not (belong.endswith("段") or belong.endswith("站")) and belong != "":
        belong += "站"
        belong = belong.replace("铁路公司站", "铁路公司").replace("地铁公司站", "铁路公司").replace(
            "公司站", "铁路公司").replace("地铁站", "铁路公司").replace("铁路站", "铁路公司")
    return belong


def updateStationBelongInfo(station, bureau, belong):
    '''从列车时刻表更新车站所属路局及车务段'''
    EXPORTER.updateStationInfo(station, {
        "belong": normalizeStationBelong(belong),
        "bureau": bureau
    })


def updatePassTrain(station, train):
    '''用字段级原子操作更新经过该站的车次，避免读-改-写覆盖。'''
    new_types = {"$each": ["客", "高"]} if train.number.startswith("G") else "客"
    EXPORTER.updateStationInfo(
        station, {"type": new_types}, ats=True, pull={"type": "通"}
    )
    EXPORTER.updateStationInfo(station, {
        "trainList": train.number
    }, ats=True)

def queryTelecodeFromName(name):
    try:
        return EXPORTER.getStationName(name)["telecode"]
    except:
        return ""

def kyLooplineStationMerge(telecode, name):
    EXPORTER.updateStationInfo(queryTelecodeFromName(name), {"telecodeAlias": telecode}, True)
