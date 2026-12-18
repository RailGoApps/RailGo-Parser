import datetime


def select_begin_day(rundays, today=None):
    # 返回今天及以后最早的有效开行日，没有则返回 None
    if today is None:
        today = datetime.date.today()

    upcoming = []
    for value in rundays:
        day = datetime.datetime.strptime(value, "%Y%m%d").date()
        if day >= today:
            upcoming.append((day, value))

    if not upcoming:
        return None
    return min(upcoming)[1]
