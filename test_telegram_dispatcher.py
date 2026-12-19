import unittest
from unittest.mock import call, patch
import tempfile
from pathlib import Path

import arcana_check
import gem_list
import telegram_dispatcher
import weather_check
import output_logger
import watcher


class FakeTelegramResponse:
    def raise_for_status(self):
        return None

    def json(self):
        return {
            "result": [
                {
                    "update_id": 41,
                    "message": {"date": 1000, "text": "/weather", "chat": {"id": 10}},
                },
                {
                    "update_id": 42,
                    "message": {"date": 1000, "text": "/arcana", "chat": {"id": 20}},
                },
            ]
        }


class TelegramDispatcherTests(unittest.TestCase):
    def test_one_poll_routes_weather_and_arcana_before_acknowledging_updates(self):
        with (
            patch.object(telegram_dispatcher, "BOT_TOKEN", "test-token"),
            patch.object(telegram_dispatcher.time, "time", return_value=1000),
            patch.object(gem_list, "read_int", side_effect=[None, None]),
            patch.object(gem_list, "http_get_retry", return_value=FakeTelegramResponse()) as get_updates,
            patch.object(gem_list, "write_int") as write_int,
            patch.object(weather_check, "build_weather_report", return_value="weather") as weather_report,
            patch.object(weather_check, "send_message") as send_weather,
            patch.object(arcana_check, "build_arcana_report", return_value="arcana") as arcana_report,
            patch.object(arcana_check, "send_message") as send_arcana,
        ):
            telegram_dispatcher.main()

        get_updates.assert_called_once()
        weather_report.assert_called_once()
        arcana_report.assert_called_once()
        send_weather.assert_called_once_with("10", "weather", "/weather")
        send_arcana.assert_called_once_with("20", "arcana", "/arcana")
        self.assertEqual(
            write_int.call_args_list,
            [
                call(gem_list.TG_OFFSET_FILE, 43),
                call(gem_list.LAST_UPD_FILE, 42),
            ],
        )

    def test_all_script_entrypoints_delegate_to_the_single_poller(self):
        with patch("telegram_dispatcher.main") as dispatcher_main:
            gem_list.main()
            weather_check.main()
            arcana_check.main()
        self.assertEqual(dispatcher_main.call_count, 3)

    def test_duplicate_update_id_is_dispatched_once(self):
        response = FakeTelegramResponse()
        response.json = lambda: {
            "result": [
                {
                    "update_id": 41,
                    "message": {"date": 1000, "text": "/weather", "chat": {"id": 10}},
                },
                {
                    "update_id": 41,
                    "message": {"date": 1000, "text": "/weather", "chat": {"id": 10}},
                },
            ]
        }
        with (
            patch.object(telegram_dispatcher, "BOT_TOKEN", "test-token"),
            patch.object(telegram_dispatcher.time, "time", return_value=1000),
            patch.object(gem_list, "read_int", side_effect=[None, None]),
            patch.object(gem_list, "http_get_retry", return_value=response),
            patch.object(gem_list, "write_int"),
            patch.object(weather_check, "build_weather_report", return_value="weather") as build,
            patch.object(weather_check, "send_message") as send,
        ):
            telegram_dispatcher.main()

        build.assert_called_once()
        send.assert_called_once_with("10", "weather", "/weather")

    def test_output_is_printed_and_written_to_latest_and_timestamped_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            latest = root / "latest_output.txt"
            with (
                patch.object(output_logger, "LOG_DIR", root / "logs"),
                patch.object(output_logger, "LATEST_OUTPUT_FILE", latest),
            ):
                saved = output_logger.record_output("/arcana", "test report")

            expected = "[/arcana]\ntest report\n"
            self.assertEqual(saved.read_text(encoding="utf-8"), expected)
            self.assertEqual(latest.read_text(encoding="utf-8"), expected)
            self.assertTrue(saved.name.startswith("scan_"))

    def test_telegram_send_calls_are_single_attempt_to_avoid_duplicates(self):
        class SendResponse:
            ok = True

            def raise_for_status(self):
                return None

        with (
            patch.object(arcana_check, "BOT_TOKEN", "test-token"),
            patch.object(weather_check, "BOT_TOKEN", "test-token"),
            patch.object(gem_list, "BOT_TOKEN", "test-token"),
            patch.object(watcher, "BOT_TOKEN", "test-token"),
            patch.object(arcana_check, "record_output"),
            patch.object(weather_check, "record_output"),
            patch.object(gem_list, "record_output"),
            patch.object(watcher, "record_output"),
            patch.object(arcana_check, "http_post_retry", return_value=SendResponse()) as arcana_post,
            patch.object(weather_check, "http_post_retry", return_value=SendResponse()) as weather_post,
            patch.object(gem_list, "http_post_retry", return_value=SendResponse()) as gem_post,
            patch.object(watcher, "http_post_retry", return_value=SendResponse()) as watcher_post,
            patch.object(watcher.time, "sleep"),
        ):
            arcana_check.send_message("10", "arcana")
            weather_check.send_message("10", "weather")
            gem_list.send_message("10", "list")
            self.assertTrue(watcher.send_telegram_alert(
                "10",
                "offer-id",
                {"title": "Test", "prismatic_gems": ["Rubiline"], "price": 25.0},
            ))

        for send_call in (arcana_post, weather_post, gem_post, watcher_post):
            self.assertEqual(send_call.call_args.kwargs["retries"], 1)


if __name__ == "__main__":
    unittest.main()
