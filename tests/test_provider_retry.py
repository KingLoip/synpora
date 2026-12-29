import json
import unittest
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from io import BytesIO
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from saas_api import _provider_request_json, _provider_error_label, _frankfurter_eur_usd_observation


def response(payload):
    return BytesIO(json.dumps(payload).encode("utf-8"))


class ProviderRetryTests(unittest.TestCase):
    @patch("time.sleep")
    @patch("urllib.request.urlopen")
    def test_retries_transient_network_error_then_succeeds(self, urlopen, sleep):
        urlopen.side_effect = [URLError("temporary network failure"), response({"ok": True})]
        result = _provider_request_json("https://provider.example/data", attempts=3)
        self.assertEqual(result, {"ok": True})
        self.assertEqual(urlopen.call_count, 2)
        sleep.assert_called_once_with(0.25)

    @patch("time.sleep")
    @patch("urllib.request.urlopen")
    def test_retries_server_error_then_succeeds(self, urlopen, sleep):
        error = HTTPError("https://provider.example/data", 503, "unavailable", {}, BytesIO(b""))
        urlopen.side_effect = [error, response({"price": 1.25})]
        result = _provider_request_json("https://provider.example/data", attempts=3)
        self.assertEqual(result, {"price": 1.25})
        self.assertEqual(urlopen.call_count, 2)
        sleep.assert_called_once_with(0.25)

    @patch("time.sleep")
    @patch("urllib.request.urlopen")
    def test_does_not_retry_authentication_or_other_permanent_4xx(self, urlopen, sleep):
        error = HTTPError("https://provider.example/data", 403, "forbidden", {}, BytesIO(b""))
        urlopen.side_effect = error
        with self.assertRaises(HTTPError):
            _provider_request_json("https://provider.example/data", attempts=3)
        urlopen.assert_called_once()
        sleep.assert_not_called()

    @patch("time.sleep")
    @patch("urllib.request.urlopen")
    def test_retry_budget_is_bounded_to_three_attempts(self, urlopen, sleep):
        urlopen.side_effect = URLError("temporary network failure")
        with self.assertRaises(URLError):
            _provider_request_json("https://provider.example/data", attempts=99)
        self.assertEqual(urlopen.call_count, 3)
        self.assertEqual(sleep.call_count, 2)

    @patch("time.sleep")
    @patch("urllib.request.urlopen")
    def test_rate_limit_respects_short_retry_after(self, urlopen, sleep):
        error = HTTPError("https://provider.example/data", 429, "rate limited",
                          {"Retry-After": "0.5"}, BytesIO(b""))
        urlopen.side_effect = [error, response({"ok": True})]
        result = _provider_request_json("https://provider.example/data", attempts=3)
        self.assertEqual(result, {"ok": True})
        self.assertEqual(urlopen.call_count, 2)
        sleep.assert_called_once_with(0.5)

    @patch("time.sleep")
    @patch("urllib.request.urlopen")
    def test_rate_limit_http_date_in_the_past_retries_without_waiting(self, urlopen, sleep):
        retry_at = datetime.now(timezone.utc) - timedelta(seconds=5)
        error = HTTPError("https://provider.example/data", 429, "rate limited",
                          {"Retry-After": format_datetime(retry_at, usegmt=True)}, BytesIO(b""))
        urlopen.side_effect = [error, response({"ok": True})]
        result = _provider_request_json("https://provider.example/data", attempts=3)
        self.assertEqual(result, {"ok": True})
        self.assertEqual(urlopen.call_count, 2)
        sleep.assert_called_once_with(0.0)

    @patch("time.sleep")
    @patch("urllib.request.urlopen")
    def test_rate_limit_with_long_retry_after_is_deferred(self, urlopen, sleep):
        error = HTTPError("https://provider.example/data", 429, "rate limited",
                          {"Retry-After": "60"}, BytesIO(b""))
        urlopen.side_effect = error
        with self.assertRaises(HTTPError):
            _provider_request_json("https://provider.example/data", timeout=5, attempts=3)
        urlopen.assert_called_once()
        sleep.assert_not_called()

    @patch("time.sleep")
    @patch("urllib.request.urlopen")
    def test_malformed_retry_after_preserves_http_error(self, urlopen, sleep):
        error = HTTPError("https://provider.example/data", 429, "rate limited",
                          {"Retry-After": "not-a-date"}, BytesIO(b""))
        urlopen.side_effect = error
        with self.assertRaises(HTTPError) as caught:
            _provider_request_json("https://provider.example/data", attempts=3)
        self.assertEqual(caught.exception.code, 429)
        urlopen.assert_called_once()
        sleep.assert_not_called()

    @patch("time.sleep")
    @patch("urllib.request.urlopen")
    def test_oversized_serialized_json_is_rejected_without_retry(self, urlopen, sleep):
        urlopen.return_value = BytesIO(json.dumps("😀" * 22000, ensure_ascii=False).encode("utf-8"))
        with self.assertRaises(ValueError):
            _provider_request_json("https://provider.example/data", attempts=3)
        urlopen.assert_called_once()
        sleep.assert_not_called()

    def test_error_label_reports_http_status_without_response_body(self):
        error = HTTPError("https://provider.example/data?token=secret", 429, "rate limited", {}, BytesIO(b"secret-body"))
        self.assertEqual(_provider_error_label(error), "HTTP 429")
        self.assertNotIn("secret", _provider_error_label(error))

    def test_error_label_reports_not_found_status_without_response_body(self):
        error = HTTPError("https://provider.example/data", 404, "not found", {}, BytesIO(b"provider details"))
        self.assertEqual(_provider_error_label(error), "HTTP 404")
        self.assertNotIn("provider details", _provider_error_label(error))



class MarketHashpriceSourceContractTests(unittest.TestCase):
    def test_hashprice_uses_documented_primary_without_unverified_stratum_fallback(self):
        source = Path(__file__).resolve().parents[1] / "saas_api.py"
        content = source.read_text(encoding="utf-8")
        self.assertIn("https://pro.startmining.io/api/market-summary", content)
        self.assertNotIn("https://stratumv2.com/api/hashprice", content)
        self.assertIn("https://api.frankfurter.dev/v2/rate/eur/usd", content)


class FrankfurterFallbackTests(unittest.TestCase):
    NOW = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc).timestamp()
    ECB = "https://api.frankfurter.dev/v2/providers/ecb/rate/eur/usd"
    BLENDED = "https://api.frankfurter.dev/v2/rate/eur/usd"

    def fetcher(self, responses):
        calls = []

        def fetch(url, ttl_seconds=3600):
            calls.append(url)
            value = responses[url]
            if isinstance(value, Exception):
                raise value
            return value

        return fetch, calls

    def test_prefers_fresh_ecb_rate(self):
        fetch, calls = self.fetcher({
            self.ECB: {"date": "2026-12-28", "rate": 1.07},
            self.BLENDED: {"date": "2026-12-28", "rate": 1.08},
        })
        observation, errors = _frankfurter_eur_usd_observation(fetch, self.NOW)
        self.assertEqual(observation["provider"], "Frankfurter ECB daily EUR/USD")
        self.assertAlmostEqual(observation["value"], 1.07)
        self.assertEqual(calls, [self.ECB])
        self.assertEqual(errors, [])

    def test_uses_fresh_blended_rate_when_ecb_fixing_is_stale(self):
        fetch, calls = self.fetcher({
            self.ECB: {"date": "2026-12-24", "rate": 1.06},
            self.BLENDED: {"date": "2026-12-28", "rate": 1.08},
        })
        observation, errors = _frankfurter_eur_usd_observation(fetch, self.NOW)
        self.assertEqual(observation["provider"], "Frankfurter blended multi-provider EUR/USD")
        self.assertAlmostEqual(observation["value"], 1.08)
        self.assertEqual(calls, [self.ECB, self.BLENDED])
        self.assertEqual(errors, ["stale_or_invalid_observation"])

    def test_rejects_stale_ecb_and_blended_rates(self):
        fetch, calls = self.fetcher({
            self.ECB: {"date": "2026-12-23", "rate": 1.06},
            self.BLENDED: {"date": "2026-12-24", "rate": 1.08},
        })
        observation, errors = _frankfurter_eur_usd_observation(fetch, self.NOW)
        self.assertIsNone(observation)
        self.assertEqual(calls, [self.ECB, self.BLENDED])
        self.assertEqual(errors, ["stale_or_invalid_observation", "stale_or_invalid_observation"])

    def test_invalid_ecb_response_falls_back_to_valid_blended_rate(self):
        fetch, calls = self.fetcher({
            self.ECB: {"date": "2026-12-28", "rate": float("nan")},
            self.BLENDED: {"date": "2026-12-28", "rate": 1.08},
        })
        observation, errors = _frankfurter_eur_usd_observation(fetch, self.NOW)
        self.assertEqual(observation["provider"], "Frankfurter blended multi-provider EUR/USD")
        self.assertEqual(calls, [self.ECB, self.BLENDED])
        self.assertEqual(errors, ["stale_or_invalid_observation"])


    def test_ecb_http_404_falls_back_to_fresh_blended_rate(self):
        not_found = HTTPError(self.ECB, 404, "not found", {}, BytesIO(b""))
        fetch, calls = self.fetcher({
            self.ECB: not_found,
            self.BLENDED: {"date": "2026-12-28", "rate": 1.08},
        })
        observation, errors = _frankfurter_eur_usd_observation(fetch, self.NOW)
        self.assertEqual(observation["provider"], "Frankfurter blended multi-provider EUR/USD")
        self.assertAlmostEqual(observation["value"], 1.08)
        self.assertEqual(calls, [self.ECB, self.BLENDED])
        self.assertEqual(errors, ["HTTP 404"])

    def test_ecb_server_error_falls_back_to_fresh_blended_rate(self):
        unavailable = HTTPError(self.ECB, 503, "unavailable", {}, BytesIO(b""))
        fetch, calls = self.fetcher({
            self.ECB: unavailable,
            self.BLENDED: {"date": "2026-12-28", "rate": 1.08},
        })
        observation, errors = _frankfurter_eur_usd_observation(fetch, self.NOW)
        self.assertEqual(observation["provider"], "Frankfurter blended multi-provider EUR/USD")
        self.assertAlmostEqual(observation["value"], 1.08)
        self.assertEqual(calls, [self.ECB, self.BLENDED])
        self.assertEqual(errors, ["HTTP 503"])




if __name__ == "__main__":
    unittest.main()
