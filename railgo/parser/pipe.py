'''核心的任务队列'''
from concurrent.futures import ThreadPoolExecutor, as_completed
import sys
import time

import tqdm
import tqdm_logging_wrapper as tqdl

from railgo.config import *
from railgo.parser.parse import *
from railgo.parser.parse.train import *
from railgo.parser.parse.station import *
from railgo.parser.errors import SkipRecord
from railgo.parser.reporting import (
    BatchReport,
    validate_batch,
    validate_station_stage,
)

PIPE_TRAIN_PROCESSORS = [
    getTrainRundays,
    getTrainMain,
    getTrainMainDowngrade,
    # getTrainMap 暂不接入
    getStopDistanceAndDiagram,
    getTrainDistanceCRGT,
    getSpeed,
    updateTrainStations,
]
PIPE_STATION_PROCESSORS = [
    getSameCityStations,
    getKyBureauBackup,
]
PIPE_TRAIN_EXPORTERS = [
    EXPORTER.exportTrainInfo,
]
PIPE_STATION_EXPORTERS = [
    EXPORTER.exportStationInfo,
]


def train(inst, pbar):
    LOGGER.info(f"{inst.number} ({inst.code}) 车次接收")
    try:
        for processor in PIPE_TRAIN_PROCESSORS:
            LOGGER.debug(
                f"{inst.number} ({inst.code})执行抓取 {processor.__name__}")
            inst = processor(inst)
            time.sleep(0.05)
        for exporter in PIPE_TRAIN_EXPORTERS:
            exporter(inst)
    finally:
        if pbar is not None:
            pbar.update(1)
    LOGGER.info(f"{inst.number} ({inst.code}) 车次完成")
    time.sleep(0.02)


def station(inst, pbar):
    LOGGER.info(f"{inst.name} ({inst.telecode}) 车站接收")
    try:
        for processor in PIPE_STATION_PROCESSORS:
            LOGGER.debug(
                f"{inst.name} ({inst.telecode}) 执行抓取 {processor.__name__}")
            inst = processor(inst)
            time.sleep(0.05)
        for exporter in PIPE_STATION_EXPORTERS:
            exporter(inst)
    finally:
        if pbar is not None:
            pbar.update(1)
    LOGGER.info(f"{inst.name} ({inst.telecode}) 车站完成")
    time.sleep(0.02)


def _wait_for_tasks(pending, report, kind):
    for future in as_completed(pending):
        inst = pending[future]
        try:
            future.result()
        except SkipRecord as exc:
            LOGGER.info("%s %s 跳过: %s", kind, report._label(kind, inst), exc)
            report.record(kind, inst, exc)
        except Exception as exc:
            LOGGER.exception(
                "%s %s 处理失败", kind, report._label(kind, inst)
            )
            report.record(kind, inst, exc)
        else:
            report.record(kind, inst)


def init_stations(executor, report):
    stations = list(stationTogether(report.station_enumeration))
    if report.station_enumeration.fatal_issues:
        LOGGER.error("车站枚举出现 %d 个致命错误，本批不发布",
                     len(report.station_enumeration.fatal_issues))
        return
    if not stations:
        LOGGER.error("没有获取到任何车站")
        return

    pbar = tqdm.tqdm(total=len(stations), desc="遍历车站", unit="个",
                     position=0, file=sys.stdout, leave=True)
    try:
        with tqdl.wrap_logging_for_tqdm(pbar, logger=LOGGER):
            pending = {
                executor.submit(station, x, pbar): x for x in stations
            }
            _wait_for_tasks(pending, report, "station")
    finally:
        pbar.close()


def init_train(executor, report):
    pbar = tqdm.tqdm(total=0, desc="遍历列车", unit="次",
                     position=1, file=sys.stdout, leave=True)
    pending = {}
    try:
        with tqdl.wrap_logging_for_tqdm(pbar, logger=LOGGER):
            try:
                for x in getTrainList(report.train_enumeration):
                    pbar.total += 1
                    pending[executor.submit(train, x, pbar)] = x
            except Exception as exc:
                LOGGER.exception("车次枚举异常")
                report.train_enumeration.add_request_failure(
                    "车次枚举: {}".format(exc)
                )
            finally:
                _wait_for_tasks(pending, report, "train")
    finally:
        pbar.close()


def launchMainPipe():
    ts = time.time()
    report = BatchReport()
    executor = ThreadPoolExecutor(max_workers=PIPE_MAX_WORKERS)
    try:
        clearStationCaches()
        EXPORTER.begin_batch()
        init_stations(executor, report)
        validate_station_stage(report)
        init_train(executor, report)
        validate_batch(report)
        counts = EXPORTER.publish_batch(report.carry_forward_keys())
        for kind, log in (
            ("车站枚举", report.station_enumeration),
            ("车次枚举", report.train_enumeration),
        ):
            if log.soft_issues:
                LOGGER.warning(
                    "%s有 %d 条记录失败（已计入阈值）: %s",
                    kind, len(log.soft_issues),
                    [issue.message for issue in log.soft_issues[:10]]
                )
        if report.failures:
            LOGGER.warning(
                "本批有 %d 条失败记录（存在旧快照时已尝试回填）: %s",
                len(report.failures), report.failures[:10]
            )
        LOGGER.info(
            "全库导出成功：车次 %d，车站 %d（失败 %d，跳过 %d）",
            counts.get("trains", 0), counts.get("stations", 0),
            report.train_failed + report.station_failed,
            report.train_skipped + report.station_skipped,
        )
        LOGGER.info("本批耗时：%.2fs", time.time() - ts)
        LOGGER.info("单批爬取完毕，结束本批运行")
        return report
    except BaseException:
        LOGGER.exception("本批抓取失败，未发布，保留上一版导出")
        try:
            EXPORTER.abort_batch()
        except Exception:
            LOGGER.exception("丢弃暂存批次失败")
        raise
    finally:
        executor.shutdown(wait=True)
        clearStationCaches()
        try:
            EXPORTER.close()
        except Exception:
            LOGGER.exception("关闭导出器失败")
