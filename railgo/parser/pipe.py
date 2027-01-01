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
from railgo.parser.errors import BatchAbortedError, SkipRecord


class BatchReport:
    '''记录单批任务结果'''

    def __init__(self):
        self.station_total = 0
        self.station_ok = 0
        self.station_skipped = 0
        self.station_failed = 0
        self.train_total = 0
        self.train_ok = 0
        self.train_skipped = 0
        self.train_failed = 0
        self.enumeration_errors = []
        self.failures = []

    def _label(self, kind, inst):
        if kind == "station":
            return "{} ({})".format(
                getattr(inst, "name", "?"), getattr(inst, "telecode", "?"))
        return "{} ({})".format(
            getattr(inst, "number", "?"), getattr(inst, "code", "?"))

    def record(self, kind, inst, error=None):
        prefix = "station" if kind == "station" else "train"
        setattr(self, prefix + "_total", getattr(self, prefix + "_total") + 1)
        if error is None:
            setattr(self, prefix + "_ok", getattr(self, prefix + "_ok") + 1)
        elif isinstance(error, SkipRecord):
            setattr(self, prefix + "_skipped",
                    getattr(self, prefix + "_skipped") + 1)
        else:
            setattr(self, prefix + "_failed",
                    getattr(self, prefix + "_failed") + 1)
            self.failures.append((kind, self._label(kind, inst), str(error)))


def _failure_ratio(failed, total):
    return float(failed) / total if total else 1.0


def validate_station_stage(report):
    reasons = []
    if report.enumeration_errors:
        reasons.extend(report.enumeration_errors)
    if report.station_ok == 0:
        reasons.append("没有成功处理的车站")
    if _failure_ratio(report.station_failed, report.station_total) > MAX_STATION_FAILURE_RATIO:
        reasons.append(
            "车站失败率 {:.2%} 超过阈值 {:.2%}".format(
                _failure_ratio(report.station_failed, report.station_total),
                MAX_STATION_FAILURE_RATIO,
            )
        )
    if reasons:
        raise BatchAbortedError("；".join(reasons))


def validate_batch(report):
    reasons = []
    if report.enumeration_errors:
        reasons.extend(report.enumeration_errors)
    if report.station_ok == 0:
        reasons.append("没有成功处理的车站")
    if report.train_ok == 0:
        reasons.append("没有成功处理的车次")
    if _failure_ratio(report.station_failed, report.station_total) > MAX_STATION_FAILURE_RATIO:
        reasons.append(
            "车站失败率 {:.2%} 超过阈值 {:.2%}".format(
                _failure_ratio(report.station_failed, report.station_total),
                MAX_STATION_FAILURE_RATIO,
            )
        )
    if _failure_ratio(report.train_failed, report.train_total) > MAX_TRAIN_FAILURE_RATIO:
        reasons.append(
            "车次失败率 {:.2%} 超过阈值 {:.2%}".format(
                _failure_ratio(report.train_failed, report.train_total),
                MAX_TRAIN_FAILURE_RATIO,
            )
        )
    if _failure_ratio(report.station_skipped, report.station_total) > MAX_STATION_SKIP_RATIO:
        reasons.append(
            "车站跳过率 {:.2%} 超过阈值 {:.2%}".format(
                _failure_ratio(report.station_skipped, report.station_total),
                MAX_STATION_SKIP_RATIO,
            )
        )
    if _failure_ratio(report.train_skipped, report.train_total) > MAX_TRAIN_SKIP_RATIO:
        reasons.append(
            "车次跳过率 {:.2%} 超过阈值 {:.2%}".format(
                _failure_ratio(report.train_skipped, report.train_total),
                MAX_TRAIN_SKIP_RATIO,
            )
        )
    if reasons:
        raise BatchAbortedError("；".join(reasons))


def train(inst, pbar):
    LOGGER.info(f"{inst.number} ({inst.code}) 车次接收")
    try:
        for x in PIPE_TRAIN_PROCESSORS:
            LOGGER.debug(f"{inst.number} ({inst.code})执行抓取 {x}")
            inst = eval(x)(inst)
            time.sleep(0.05)
        for x in PIPE_TRAIN_EXPORTERS:
            eval(x)(inst)
    finally:
        if pbar is not None:
            pbar.update(1)
    LOGGER.info(f"{inst.number} ({inst.code}) 车次完成")
    time.sleep(0.02)


def station(inst, pbar):
    LOGGER.info(f"{inst.name} ({inst.telecode}) 车站接收")
    try:
        for x in PIPE_STATION_PROCESSORS:
            LOGGER.debug(f"{inst.name} ({inst.telecode}) 执行抓取 {x}")
            inst = eval(x)(inst)
            time.sleep(0.05)
        for x in PIPE_STATION_EXPORTERS:
            eval(x)(inst)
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
    stations = list(stationTogether(report.enumeration_errors))
    if report.enumeration_errors:
        LOGGER.error("车站枚举出现 %d 个错误，本批不发布",
                     len(report.enumeration_errors))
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
                for x in getTrainList(report.enumeration_errors):
                    pbar.total += 1
                    pending[executor.submit(train, x, pbar)] = x
            except Exception as exc:
                LOGGER.exception("车次枚举异常")
                report.enumeration_errors.append("车次枚举: {}".format(exc))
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
        counts = EXPORTER.publish_batch()
        if report.failures:
            LOGGER.warning(
                "本批有 %d 条失败记录未写入: %s",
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
