import unittest
from unittest.mock import call, patch

import arcana_check
import gem_list
import telegram_dispatcher
import weather_check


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
        send_weather.assert_called_once_with("10", "weather")
        send_arcana.assert_called_once_with("20", "arcana")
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


if __name__ == "__main__":
    unittest.main()
