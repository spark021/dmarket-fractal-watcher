import unittest
from unittest.mock import patch

import requests

import watcher


class FakeResponse:
    def __init__(self, status_code: int, text: str = "", headers: dict | None = None):
        self.status_code = status_code
        self.ok = 200 <= status_code < 400
        self.text = text
        self.headers = headers or {}


class WatcherRetryTests(unittest.TestCase):
    def test_get_retries_network_error_and_server_error(self):
        success = FakeResponse(200)
        with (
            patch.object(
                watcher.HTTP,
                "get",
                side_effect=[requests.ConnectionError("reset"), FakeResponse(503), success],
            ) as get,
            patch.object(watcher.time, "sleep"),
        ):
            response = watcher.http_get_retry("https://example.test/offers")

        self.assertIs(response, success)
        self.assertEqual(get.call_count, 3)

    def test_post_retries_rate_limit_then_succeeds(self):
        success = FakeResponse(200)
        with (
            patch.object(
                watcher.HTTP,
                "post",
                side_effect=[FakeResponse(429), success],
            ) as post,
            patch.object(watcher.time, "sleep"),
        ):
            response = watcher.http_post_retry(
                "https://example.test/send",
                json_payload={"text": "test"},
            )

        self.assertIs(response, success)
        self.assertEqual(post.call_count, 2)

    def test_get_does_not_retry_permanent_client_error(self):
        response_400 = FakeResponse(400)
        with (
            patch.object(watcher.HTTP, "get", return_value=response_400) as get,
            patch.object(watcher.time, "sleep") as sleep,
        ):
            response = watcher.http_get_retry("https://example.test/offers")

        self.assertIs(response, response_400)
        get.assert_called_once()
        sleep.assert_not_called()

    def test_get_respects_retry_after_for_rate_limits(self):
        limited = FakeResponse(429, headers={"Retry-After": "4"})
        success = FakeResponse(200)
        with (
            patch.object(watcher.HTTP, "get", side_effect=[limited, success]),
            patch.object(watcher.time, "sleep") as sleep,
        ):
            response = watcher.http_get_retry("https://example.test/offers")

        self.assertIs(response, success)
        sleep.assert_called_once_with(4.0)


if __name__ == "__main__":
    unittest.main()
