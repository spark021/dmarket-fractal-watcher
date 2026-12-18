import unittest
from unittest.mock import patch

import immortal_check
import telegram_dispatcher


class ImmortalCheckTests(unittest.TestCase):
    def test_groups_by_title_caps_prices_and_keeps_three_cheapest(self):
        offers = [
            {"title": "Immortal Item", "priceCents": cents, "rarity": "Immortal"}
            for cents in (1500, 1000, 2500, 2000, 30100)
        ]
        offers.extend([
            {"title": "Non-Immortal", "priceCents": 500, "rarity": "Rare"},
            {"title": "No price"},
        ])

        with patch.object(immortal_check, "MAX_PRICE", 300.0):
            groups = immortal_check.group_immortal_offers(offers)

        self.assertEqual(groups, [("Immortal Item", [10.0, 15.0, 20.0])])

    def test_request_uses_dmarket_immortal_rarity_filter(self):
        class FakeResponse:
            def raise_for_status(self):
                return None

            def json(self):
                return {"offers": [], "pageToken": ""}

        with patch.object(immortal_check.watcher, "http_get_retry", return_value=FakeResponse()) as get:
            self.assertEqual(immortal_check.fetch_immortal_offers(), [])

        request_url = get.call_args.args[0]
        self.assertIn("treeFilters=rarity%5B%5D=immortal", request_url)

    def test_report_lists_at_most_three_prices(self):
        offers = [
            {"title": "Immortal Item", "priceCents": cents, "rarity": "Immortal"}
            for cents in (3000, 1000, 2000, 4000)
        ]
        with patch.object(immortal_check, "fetch_immortal_offers", return_value=offers):
            report = "\n".join(immortal_check.build_immortal_reports())

        self.assertIn("<b>$10.00</b> • <b>$20.00</b> • <b>$30.00</b>", report)
        self.assertNotIn("$40.00", report)

    def test_immortal_command_routes_to_report(self):
        class FakeResponse:
            def raise_for_status(self):
                return None

            def json(self):
                return {
                    "result": [
                        {
                            "update_id": 51,
                            "message": {
                                "date": 1000,
                                "text": "/immortal",
                                "chat": {"id": 10},
                            },
                        }
                    ]
                }

        with (
            patch.object(telegram_dispatcher, "BOT_TOKEN", "test-token"),
            patch.object(telegram_dispatcher.time, "time", return_value=1000),
            patch.object(telegram_dispatcher.gem_list, "read_int", side_effect=[None, None]),
            patch.object(
                telegram_dispatcher.gem_list,
                "http_get_retry",
                return_value=FakeResponse(),
            ),
            patch.object(telegram_dispatcher.gem_list, "write_int"),
            patch.object(immortal_check, "build_immortal_reports", return_value=["report"]) as build,
            patch.object(telegram_dispatcher.gem_list, "send_message") as send,
        ):
            telegram_dispatcher.main()

        build.assert_called_once()
        send.assert_called_once_with("10", "report")


if __name__ == "__main__":
    unittest.main()
