import unittest
from unittest.mock import patch

import arcana_check


class ArcanaOfferFilteringTests(unittest.TestCase):
    def test_requires_exact_item_title(self):
        self.assertTrue(
            arcana_check.is_matching_arcana_offer(
                {"title": "  FRactal Horns of Inner Abysm "},
                "Fractal Horns of Inner Abysm",
            )
        )
        self.assertFalse(
            arcana_check.is_matching_arcana_offer(
                {"title": "Inscribed Fractal Horns of Inner Abysm"},
                "Fractal Horns of Inner Abysm",
            )
        )

    def test_filters_low_price_outlier_and_keeps_normal_market_range(self):
        prices = [6.0, 20.0, 21.0, 22.0, 22.0, 23.0, 24.0, 25.0, 26.0]
        filtered = arcana_check.filter_low_price_outliers(prices)
        self.assertNotIn(6.0, filtered)
        self.assertEqual(min(filtered), 20.0)

    def test_trade_lock_metadata_handles_boolean_strings_and_zero_duration(self):
        self.assertTrue(arcana_check.is_trade_locked({"tradable": "false"}))
        self.assertFalse(arcana_check.is_trade_locked({"isTradable": "true"}))
        self.assertFalse(arcana_check.is_trade_locked({"tradeLockDuration": "0s"}))
        self.assertTrue(arcana_check.is_trade_locked({"tradeLockDays": "7 days"}))
        self.assertTrue(arcana_check.is_trade_locked({"tradeLock": {"isLocked": True}}))

    def test_minimum_prices_excludes_other_item_variants(self):
        title = "Demon Eater"
        offers = [
            {"title": title, "priceCents": 2000},
            {"title": title, "priceCents": 2100},
            {"title": title, "priceCents": 2200},
            {"title": title, "priceCents": 2300},
            {"title": title, "priceCents": 2400},
            {"title": "Inscribed Demon Eater", "priceCents": 500},
        ]
        self.assertEqual(arcana_check._minimum_prices(offers, title), (None, 20.0))

    def test_aggregated_target_title_matching_ignores_case_and_extra_spaces(self):
        class FakeResponse:
            ok = True

            def json(self):
                return {
                    "aggregatedPrices": [
                        {"title": "  bladeform   legacy ", "orderBestPrice": 1200}
                    ]
                }

        with patch.object(arcana_check, "http_post_retry", return_value=FakeResponse()):
            targets = arcana_check.fetch_all_highest_targets(["Bladeform Legacy"])
        self.assertEqual(targets, {"Bladeform Legacy": 12.0})

    def test_profit_buys_at_listing_and_sells_to_target_after_fee(self):
        self.assertEqual(
            arcana_check.calc_profit(target_price=14.22, listing_price=23.13),
            (-9.62, -41.59),
        )

    def test_listing_pagination_finds_exact_arcana_after_fuzzy_results(self):
        class FakeResponse:
            def __init__(self, offers, token=""):
                self._offers = offers
                self._token = token

            def raise_for_status(self):
                return None

            def json(self):
                return {"offers": self._offers, "pageToken": self._token}

        pages = [
            FakeResponse(
                [{"title": "Bladeform Legacy - Mask", "priceCents": 1000}],
                "second-page",
            ),
            FakeResponse(
                [
                    {"title": "Bladeform Legacy", "priceCents": 12000, "tradable": True},
                    {"title": "Bladeform Legacy", "priceCents": 12500, "tradable": False},
                    {"title": "Exalted Bladeform Legacy", "priceCents": 9000},
                ],
            ),
        ]
        with (
            patch.object(arcana_check, "http_get_retry", side_effect=pages) as get,
            patch.object(arcana_check.time, "sleep"),
        ):
            prices = arcana_check.fetch_lowest_sell_prices("Bladeform Legacy")

        self.assertEqual(prices, (125.0, 120.0))
        self.assertEqual(get.call_count, 2)
        self.assertIn("pageToken=second-page", get.call_args_list[1].args[0])


if __name__ == "__main__":
    unittest.main()
