import unittest
from unittest import mock

import requests

from railgo.parser.utils import client_web


class FakeResponse(object):
    def __init__(self, status_code=200, headers=None):
        self.status_code = status_code
        self.headers = headers or {}
        self.text = ""
        self.content = b""

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(
                "HTTP {}".format(self.status_code), response=self
            )


class FakeSession(object):
    def __init__(self):
        self.outcomes = []
        self.calls = []

    def request(self, method, url, **kwargs):
        self.calls.append((method, url, kwargs))
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class RequestRetryTests(unittest.TestCase):
    def setUp(self):
        self.session = FakeSession()
        session_patch = mock.patch.object(
            client_web, "_get_session", return_value=self.session
        )
        sleep_patch = mock.patch.object(client_web.time, "sleep")
        session_patch.start()
        sleep_patch.start()
        self.addCleanup(session_patch.stop)
        self.addCleanup(sleep_patch.stop)

    def test_retries_retryable_status_then_succeeds(self):
        self.session.outcomes = [
            FakeResponse(503, {"Retry-After": "0"}),
            FakeResponse(200),
        ]

        response = client_web._request(
            "GET", "https://example.test/api", max_attempts=3
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(self.session.calls), 2)

    def test_connection_error_is_final_after_attempts(self):
        self.session.outcomes = [
            requests.ConnectionError("connection reset")
        ] * 3

        with self.assertRaises(ConnectionError) as raised:
            client_web._request(
                "GET", "https://example.test/api", max_attempts=3
            )

        self.assertEqual(
            str(raised.exception),
            "Request GET https://example.test/api failed after 3 attempt(s): "
            "connection reset",
        )
        self.assertEqual(len(self.session.calls), 3)

    def test_retry_log_is_english(self):
        self.session.outcomes = [FakeResponse(500), FakeResponse(200)]

        with mock.patch.object(client_web.LOGGER, "warning") as warning:
            client_web._request(
                "GET", "https://example.test/api", max_attempts=2
            )

        self.assertIn("Request failed; retrying", warning.call_args[0][0])

    def test_non_retryable_status_raises_http_error(self):
        self.session.outcomes = [FakeResponse(404)]

        with self.assertRaises(requests.HTTPError):
            client_web._request("GET", "https://example.test/api")

        self.assertEqual(len(self.session.calls), 1)


if __name__ == "__main__":
    unittest.main()
