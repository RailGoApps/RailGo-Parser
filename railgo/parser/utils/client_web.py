'''网络请求'''
from email.utils import parsedate_to_datetime
import datetime
import random
import threading
import time
import warnings

import requests
from urllib3.exceptions import InsecureRequestWarning

from railgo.config import (
    LOGGER,
    HTTP_TIMEOUT,
    HTTP_MAX_ATTEMPTS,
    HTTP_BACKOFF_BASE,
    HTTP_BACKOFF_MAX,
    HTTP_RETRY_STATUS_CODES,
    HTTP_VERIFY_SSL,
)

warnings.filterwarnings("ignore", category=InsecureRequestWarning)

_thread_local = threading.local()


def _get_session():
    session = getattr(_thread_local, "session", None)
    if session is None:
        session = requests.Session()
        session.verify = HTTP_VERIFY_SSL
        _thread_local.session = session
    return session


def _retry_after_seconds(response):
    value = (getattr(response, "headers", None) or {}).get("Retry-After")
    if not value:
        return None
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        try:
            retry_at = parsedate_to_datetime(value)
            if retry_at.tzinfo is None:
                retry_at = retry_at.replace(tzinfo=datetime.timezone.utc)
            seconds = (retry_at - datetime.datetime.now(
                datetime.timezone.utc)).total_seconds()
        except (TypeError, ValueError, OverflowError):
            return None
    return max(0.0, min(seconds, HTTP_BACKOFF_MAX))


def _retry_delay(attempt, response=None):
    delay = min(HTTP_BACKOFF_MAX, HTTP_BACKOFF_BASE * (2 ** attempt))
    retry_after = _retry_after_seconds(response)
    if retry_after is not None:
        delay = max(delay, retry_after)
    delay = min(delay, HTTP_BACKOFF_MAX)
    return delay + random.uniform(0, min(0.5, delay * 0.1))


def _request(method, url, headers=None, data=None, json=None,
             timeout=None, max_attempts=None):
    timeout = HTTP_TIMEOUT if timeout is None else timeout
    attempts = HTTP_MAX_ATTEMPTS if max_attempts is None else int(max_attempts)
    if attempts < 1:
        raise ValueError("max_attempts 必须大于等于 1")

    session = _get_session()
    last_error = None
    for attempt in range(attempts):
        try:
            request_kwargs = {"headers": headers or {}, "timeout": timeout}
            if data is not None:
                request_kwargs["data"] = data
            if json is not None:
                request_kwargs["json"] = json
            response = session.request(method, url, **request_kwargs)
        except (requests.ConnectionError, requests.Timeout) as exc:
            last_error = exc
            response = None
        except requests.RequestException:
            raise
        else:
            if response.status_code == 200:
                return response
            if response.status_code not in HTTP_RETRY_STATUS_CODES:
                response.raise_for_status()
                raise requests.HTTPError(
                    "HTTP {} for {}".format(response.status_code, url),
                    response=response,
                )
            last_error = requests.ConnectionError(
                "HTTP {} for {}".format(response.status_code, url)
            )

        if attempt + 1 >= attempts:
            break
        delay = _retry_delay(attempt, response)
        LOGGER.warning(
            "请求失败，%.2fs 后重试 (%s %s, %d/%d): %s",
            delay, method, url, attempt + 1, attempts, last_error
        )
        time.sleep(delay)

    raise ConnectionError(
        "请求 {} 失败，共尝试 {} 次: {}".format(url, attempts, last_error)
    ) from last_error


def get(url, headers=None, data=None, timeout=None, max_attempts=None):
    return _request(
        "GET", url, headers=headers, data=data, timeout=timeout,
        max_attempts=max_attempts
    )


def post(url, headers=None, json=None, data=None, timeout=None,
         max_attempts=None):
    return _request(
        "POST", url, headers=headers, json=json, data=data, timeout=timeout,
        max_attempts=max_attempts
    )
