from datetime import datetime, timezone
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import gem_list
import watcher


class SoldItemsTests(unittest.TestCase):
    def test_disappeared_offer_is_not_recorded_as_sold(self):
        previous = {
            "removed-offer": {
                "title": "Fractal Horns of Inner Abysm",
                "prismatic_gems": ["Rubiline"],
                "price": 25.0,
            }
        }
        sold = {}

        with tempfile.TemporaryDirectory() as directory:
            with patch.object(watcher, "SOLD_FILE", Path(directory) / "sold.json"):
                watcher.update_sold_items(previous, set(), sold)

        self.assertEqual(sold, {})

    def test_unverified_legacy_entries_are_preserved_but_not_reported(self):
        legacy = {
            "removed-offer": {
                "title": "Fractal Horns of Inner Abysm",
                "prismatic_gems": ["Rubiline"],
                "price": 25.0,
                "sold_ts": int(datetime.now(timezone.utc).timestamp()),
            }
        }
        sold = dict(legacy)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sold.json"
            path.write_text(json.dumps(legacy), encoding="utf-8")
            with patch.object(watcher, "SOLD_FILE", path):
                watcher.update_sold_items({}, set(), sold)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), legacy)
        self.assertEqual(sold, legacy)
        self.assertEqual(gem_list.build_sold_chunks(legacy), [
            "📭 در ۷ روز گذشته فروش موفق تأییدشده‌ای ثبت نشده است."
        ])

    def test_explicitly_confirmed_sale_is_reported(self):
        now = int(datetime.now(timezone.utc).timestamp())
        sale = {
            "title": "Fractal Horns of Inner Abysm",
            "prismatic_gems": ["Rubiline"],
            "price": 25.0,
            "sold_ts": now,
            "sold_at": datetime.fromtimestamp(now, timezone.utc).isoformat(),
            "sale_status": "sold",
            "sale_confirmed": True,
            "sale_source": "dmarket",
        }

        report = "\n".join(gem_list.build_sold_chunks({"confirmed-offer": sale}))

        self.assertIn("Rubiline", report)
        self.assertIn("$25.00", report)

    def test_confirmed_sale_without_gem_metadata_is_still_reported(self):
        now = int(datetime.now(timezone.utc).timestamp())
        sale = {
            "title": "Dota Item",
            "price": 23.13,
            "sold_ts": now,
            "sale_status": "sold",
            "sale_confirmed": True,
            "sale_source": "dmarket-user-closed-offers",
        }

        report = "\n".join(gem_list.build_sold_chunks({"sale-id": sale}))

        self.assertIn("Dota Item", report)
        self.assertIn("$23.13", report)

    def test_removed_expired_and_delisted_statuses_are_not_sales(self):
        now = int(datetime.now(timezone.utc).timestamp())
        entries = {
            status: {
                "prismatic_gems": ["Rubiline"],
                "price": 25.0,
                "sold_ts": now,
                "sale_status": status,
                "sale_confirmed": True,
                "sale_source": "dmarket",
            }
            for status in ("removed", "expired", "delisted")
        }

        report = "\n".join(gem_list.build_sold_chunks(entries))

        self.assertIn("فروش موفق تأییدشده‌ای ثبت نشده", report)
        self.assertNotIn("$25.00", report)

    def test_watcher_preserves_recent_sales_but_only_confirms_verified_records(self):
        now = int(datetime.now(timezone.utc).timestamp())
        sold = {
            "confirmed-offer": {
                "title": "Confirmed sale",
                "prismatic_gems": ["Rubiline"],
                "price": 25.0,
                "sold_ts": now,
                "sale_status": "sold",
                "sale_confirmed": True,
                "sale_source": "dmarket",
            },
            "unknown-offer": {"title": "Unverified delisting", "sold_ts": now},
        }
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(watcher, "SOLD_FILE", Path(directory) / "sold.json"):
                watcher.update_sold_items({}, set(), sold)

        self.assertEqual(set(sold), {"confirmed-offer", "unknown-offer"})
        report = "\n".join(gem_list.build_sold_chunks(sold))
        self.assertIn("Rubiline", report)
        self.assertNotIn("Unverified delisting", report)

    def test_user_closed_sales_only_keeps_successful_trades_and_pages(self):
        now = int(datetime.now(timezone.utc).timestamp())

        class FakeResponse:
            def __init__(self, payload):
                self.payload = payload

            def raise_for_status(self):
                return None

            def json(self):
                return self.payload

        pages = [
            FakeResponse({
                "Trades": [
                    {
                        "OfferID": "actual-sale",
                        "Title": "Dota Item",
                        "Price": {"Amount": 23.13, "Currency": "USD"},
                        "OfferClosedAt": str(now),
                        "Status": "successful",
                    },
                    {
                        "OfferID": "reverted",
                        "Title": "Not Sold",
                        "Price": {"Amount": 4.0, "Currency": "USD"},
                        "OfferClosedAt": str(now),
                        "Status": "reverted",
                    },
                ],
                "Cursor": "next",
            }),
            FakeResponse({"Trades": [], "Cursor": ""}),
        ]
        with (
            patch.dict("os.environ", {
                "DMARKET_PUBLIC_KEY": "public",
                "DMARKET_PRIVATE_KEY": "00" * 32,
            }),
            patch.object(watcher, "http_get_retry", side_effect=pages) as get,
        ):
            sales = watcher.fetch_user_closed_sales()

        self.assertEqual(set(sales), {"actual-sale"})
        self.assertEqual(sales["actual-sale"]["sale_status"], "sold")
        self.assertEqual(sales["actual-sale"]["price"], 23.13)
        self.assertEqual(get.call_count, 2)
        self.assertIn("Status=successful", get.call_args_list[0].args[0])
        self.assertIn("Cursor=next", get.call_args_list[1].args[0])

    def test_closed_sales_require_account_api_credentials(self):
        with (
            patch.dict("os.environ", {}, clear=True),
            patch.object(watcher, "http_get_retry") as get,
        ):
            self.assertIsNone(watcher.fetch_user_closed_sales())
        get.assert_not_called()


if __name__ == "__main__":
    unittest.main()
