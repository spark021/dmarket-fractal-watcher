import hashlib
import hmac
import os
import unittest
from unittest.mock import patch

import arcana_check
import dmarket_signing
import watcher
import weather_check


class DMarketSigningTests(unittest.TestCase):
    def test_api_callers_share_the_same_signer(self):
        self.assertIs(arcana_check.sign_dmarket_request, dmarket_signing.sign_dmarket_request)
        self.assertIs(weather_check.sign_dmarket_request, dmarket_signing.sign_dmarket_request)
        self.assertIs(watcher.sign_dmarket_request, dmarket_signing.sign_dmarket_request)

    def test_hmac_fallback_signs_method_path_body_and_timestamp(self):
        with patch.dict(
            os.environ,
            {"DMARKET_PUBLIC_KEY": "public", "DMARKET_PRIVATE_KEY": "secret"},
        ), patch.object(dmarket_signing.time, "time", return_value=1234):
            headers = dmarket_signing.sign_dmarket_request(
                "POST",
                "/path",
                body='{"ok":true}',
                is_json=True,
            )

        message = b'POST/path{"ok":true}1234'
        expected = hmac.new(b"secret", message, hashlib.sha256).hexdigest()
        self.assertEqual(headers["X-Request-Sign"], f"dmar {expected}")
        self.assertEqual(headers["X-Sign-Date"], "1234")
        self.assertEqual(headers["Content-Type"], "application/json")


if __name__ == "__main__":
    unittest.main()
