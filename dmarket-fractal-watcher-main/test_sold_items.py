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

    def test_unverified_legacy_entries_are_removed_and_not_reported(self):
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
            with patch.object(watcher, "SOLD_FILE", path):
                watcher.update_sold_items({}, set(), sold)
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {})
        self.assertEqual(gem_list.build_sold_chunks(legacy), [
            "📭 در ۷ روز گذشته هیچ آیتم Prismatic Gem فروخته‌شده‌ای ثبت نشده است."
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

        self.assertIn("هیچ آیتم", report)
        self.assertNotIn("$25.00", report)

    def test_watcher_preserves_only_recent_confirmed_sales(self):
        now = int(datetime.now(timezone.utc).timestamp())
        sold = {
            "confirmed-offer": {
                "sold_ts": now,
                "sale_status": "sold",
                "sale_confirmed": True,
                "sale_source": "dmarket",
            },
            "unknown-offer": {"sold_ts": now},
        }
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(watcher, "SOLD_FILE", Path(directory) / "sold.json"):
                watcher.update_sold_items({}, set(), sold)

        self.assertEqual(set(sold), {"confirmed-offer"})


if __name__ == "__main__":
    unittest.main()
