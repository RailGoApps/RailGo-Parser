class RailGoError(Exception):
    pass


class DataValidationError(RailGoError):
    pass


class SkipRecord(RailGoError):
    pass


class ExportError(RailGoError):
    pass


class BatchAbortedError(RailGoError):
    pass
