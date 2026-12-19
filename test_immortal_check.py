import unittest
from unittest.mock import patch

import requests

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
            scan = immortal_check.fetch_immortal_offers()

        self.assertEqual(scan.offers, [])
        self.assertTrue(scan.complete)
        request_url = get.call_args.args[0]
        self.assertIn("treeFilters=rarity%5B%5D=immortal", request_url)

    def test_report_lists_at_most_three_prices(self):
        offers = [
            {"title": "Immortal Item", "priceCents": cents, "rarity": "Immortal"}
            for cents in (3000, 1000, 2000, 4000)
        ]
        with patch.object(
            immortal_check,
            "fetch_immortal_offers",
            return_value=immortal_check.ImmortalScan(offers, True, 1),
        ):
            report = "\n".join(immortal_check.build_immortal_reports())

        self.assertIn("<b>$10.00</b> • <b>$20.00</b> • <b>$30.00</b>", report)
        self.assertNotIn("$40.00", report)
        self.assertIn("وضعیت: کامل", report)

    def test_fetch_paginates_until_price_cap_and_reports_listing_count(self):
        class FakeResponse:
            def __init__(self, offers, token=""):
                self._offers = offers
                self._token = token

            def raise_for_status(self):
                return None

            def json(self):
                return {"offers": self._offers, "pageToken": self._token}

        first_page = [
            {"offerId": f"cheap-{index}", "title": "Cheap Item", "priceCents": 5}
            for index in range(100)
        ]
        second_page = [
            {"offerId": "higher", "title": "Higher Item", "priceCents": 25000},
            {"offerId": "over-cap", "title": "Over Cap", "priceCents": 30100},
        ]
        with (
            patch.object(immortal_check.watcher, "LIMIT", 100),
            patch.object(
                immortal_check.watcher,
                "http_get_retry",
                side_effect=[FakeResponse(first_page, "page-2"), FakeResponse(second_page)],
            ) as get,
            patch.object(immortal_check, "MAX_PRICE", 300.0),
            patch.object(immortal_check.time, "sleep"),
        ):
            scan = immortal_check.fetch_immortal_offers()

        self.assertTrue(scan.complete)
        self.assertEqual(scan.pages_fetched, 2)
        self.assertEqual(get.call_count, 2)
        self.assertEqual(len(scan.offers), 101)
        self.assertNotIn("over-cap", {offer["offerId"] for offer in scan.offers})

    def test_rate_limit_after_a_page_marks_report_incomplete(self):
        class FakeResponse:
            def __init__(self, status_code, payload):
                self.status_code = status_code
                self.payload = payload

            def raise_for_status(self):
                if self.status_code >= 400:
                    raise requests.HTTPError(f"HTTP {self.status_code}")

            def json(self):
                return self.payload

        page = FakeResponse(200, {
            "offers": [{"offerId": "offer-1", "title": "Immortal Item", "priceCents": 100}],
            "pageToken": "next",
        })
        rate_limited = FakeResponse(429, {})
        with patch.object(
            immortal_check.watcher,
            "http_get_retry",
            side_effect=[page, rate_limited],
        ):
            scan = immortal_check.fetch_immortal_offers()

        self.assertFalse(scan.complete)
        self.assertEqual(scan.pages_fetched, 1)
        with patch.object(immortal_check, "fetch_immortal_offers", return_value=scan):
            report = "\n".join(immortal_check.build_immortal_reports())
        self.assertIn("ناقص", report)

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
        send.assert_called_once_with("10", "report", "/immortal")


if __name__ == "__main__":
    unittest.main()
