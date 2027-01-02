'''批次统计、枚举错误分级与发布前校验。'''
from railgo.config import (
    MAX_ENUMERATION_RECORD_FAILURE_RATIO,
    MAX_STATION_FAILURE_RATIO,
    MAX_STATION_SKIP_RATIO,
    MAX_TRAIN_FAILURE_RATIO,
    MAX_TRAIN_SKIP_RATIO,
)
from railgo.parser.errors import BatchAbortedError, SkipRecord


class EnumerationIssue(object):
    '''单条枚举错误。请求级错误视为致命，单条记录错误按阈值容忍。'''

    __slots__ = ("message", "fatal", "key", "kind")

    def __init__(self, message, fatal=False, key=None, kind=None):
        self.message = str(message)
        self.fatal = fatal
        self.key = key
        self.kind = kind

    def __str__(self):
        return self.message


class EnumerationLog(object):
    '''记录枚举请求与记录级错误，供批次校验和失败键回填使用。'''

    def __init__(self):
        self.issues = []
        self.request_total = 0
        self.request_failed = 0
        self.record_total = 0
        self.record_failed = 0

    def add_request_success(self):
        self.request_total += 1

    def add_request_failure(self, message):
        self.request_total += 1
        self.request_failed += 1
        self.issues.append(EnumerationIssue(message, fatal=True))

    def add_record_success(self, count=1):
        if count > 0:
            self.record_total += count

    def add_record_failure(self, message, key=None, kind=None):
        self.record_total += 1
        self.record_failed += 1
        self.issues.append(
            EnumerationIssue(message, fatal=False, key=key, kind=kind)
        )

    @property
    def fatal_issues(self):
        return [issue for issue in self.issues if issue.fatal]

    @property
    def soft_issues(self):
        return [issue for issue in self.issues if not issue.fatal]

    @property
    def record_failure_ratio(self):
        if not self.record_total:
            return 0.0
        return float(self.record_failed) / self.record_total


class BatchReport(object):
    '''记录单批任务结果。'''

    def __init__(self):
        self.station_total = 0
        self.station_ok = 0
        self.station_skipped = 0
        self.station_failed = 0
        self.train_total = 0
        self.train_ok = 0
        self.train_skipped = 0
        self.train_failed = 0
        self.station_enumeration = EnumerationLog()
        self.train_enumeration = EnumerationLog()
        self.failures = []
        self.failed_train_codes = set()
        self.failed_station_telecodes = set()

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
                    getattr(self, prefix + "_skipped", 0) + 1)
        else:
            setattr(self, prefix + "_failed",
                    getattr(self, prefix + "_failed", 0) + 1)
            self.failures.append((kind, self._label(kind, inst), str(error)))
            if kind == "station":
                key = getattr(inst, "telecode", "")
                if key:
                    self.failed_station_telecodes.add(key)
            else:
                key = getattr(inst, "code", "")
                if key:
                    self.failed_train_codes.add(key)

    def carry_forward_keys(self):
        '''返回需要从上版快照回填的失败车次/车站键。'''
        trains = set(self.failed_train_codes)
        stations = set(self.failed_station_telecodes)
        for issue in self.train_enumeration.issues:
            if issue.key and issue.kind in (None, "train"):
                trains.add(issue.key)
        for issue in self.station_enumeration.issues:
            if issue.key and issue.kind in (None, "station"):
                stations.add(issue.key)
        return {"trains": trains, "stations": stations}


def _failure_ratio(failed, total):
    return float(failed) / total if total else 1.0


def _enumeration_reasons(log, label):
    reasons = [issue.message for issue in log.fatal_issues]
    ratio = log.record_failure_ratio
    if ratio > MAX_ENUMERATION_RECORD_FAILURE_RATIO:
        reasons.append(
            "{}记录失败率 {:.2%} 超过阈值 {:.2%}".format(
                label, ratio, MAX_ENUMERATION_RECORD_FAILURE_RATIO,
            )
        )
    return reasons


def validate_station_stage(report):
    reasons = _enumeration_reasons(report.station_enumeration, "车站枚举")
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
    reasons = _enumeration_reasons(report.station_enumeration, "车站枚举")
    reasons.extend(_enumeration_reasons(report.train_enumeration, "车次枚举"))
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
