import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib import error

from sender_service import (
    AppConfig,
    HttpSenderService,
    RetryPolicy,
    SenderSettings,
    render_payload_template,
    save_config,
)


class FakeResponse:
    def __init__(self, status_code=200, body="ok"):
        self.status_code = status_code
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def getcode(self):
        return self.status_code

    def read(self):
        return self.body.encode("utf-8")


class SenderServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.config_path = Path(self.temp_dir.name) / "sender_config.json"
        config = AppConfig(
            settings=SenderSettings(
                server_url="http://127.0.0.1:8080/command",
                http_method="POST",
                headers={"Content-Type": "application/json"},
                timeout_seconds=1.5,
                retry_policy=RetryPolicy(
                    max_attempts=3,
                    delay_seconds=0.01,
                    backoff_multiplier=1.0,
                ),
                active_template="NumberUpdate",
            ),
            payload_templates={
                "NumberUpdate": {
                    "msgType": "NumberUpdate",
                    "payload": {"value": "__VALUE__"},
                }
            },
        )
        save_config(config, self.config_path)
        self.service = HttpSenderService(self.config_path)

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_render_default_template(self):
        payload = render_payload_template(
            {"msgType": "NumberUpdate", "payload": {"value": "__VALUE__"}},
            123,
        )
        self.assertEqual(
            payload,
            {"msgType": "NumberUpdate", "payload": {"value": 123}},
        )

    def test_build_request_payload_uses_selected_template(self):
        settings, body = self.service.build_request_payload(321)
        self.assertEqual(settings.server_url, "http://127.0.0.1:8080/command")
        self.assertEqual(
            json.loads(body),
            {"msgType": "NumberUpdate", "payload": {"value": 321}},
        )

    @mock.patch("sender_service.request.urlopen")
    def test_send_value_success(self, mock_urlopen):
        mock_urlopen.return_value = FakeResponse(status_code=202, body='{"ok":true}')
        result = self.service.send_value(7)

        self.assertTrue(result.success)
        self.assertEqual(result.status_code, 202)
        self.assertEqual(json.loads(result.request_body)["payload"]["value"], 7)
        self.assertEqual(result.attempts, 1)

    @mock.patch("sender_service.time.sleep")
    @mock.patch("sender_service.request.urlopen")
    def test_retry_until_success(self, mock_urlopen, mock_sleep):
        mock_urlopen.side_effect = [
            error.URLError("timed out"),
            FakeResponse(status_code=200, body='{"ok":true}'),
        ]

        result = self.service.send_value(9)

        self.assertTrue(result.success)
        self.assertEqual(result.attempts, 2)
        mock_sleep.assert_called_once()

    @mock.patch("sender_service.time.sleep")
    @mock.patch("sender_service.request.urlopen")
    def test_retry_exhaustion_returns_clear_error(self, mock_urlopen, mock_sleep):
        mock_urlopen.side_effect = error.URLError("unreachable")

        result = self.service.send_value(11)

        self.assertFalse(result.success)
        self.assertIn("Network error", result.error_message)
        self.assertEqual(result.attempts, 3)
        self.assertEqual(mock_sleep.call_count, 2)

    def test_unknown_template_raises(self):
        with self.assertRaises(ValueError):
            self.service.build_request_payload(5, template_name="MissingTemplate")


if __name__ == "__main__":
    unittest.main()
