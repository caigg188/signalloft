import base64
import datetime as dt
import unittest
from unittest.mock import patch

from signalloft import quota, subscriptions, util


class QuotaTest(unittest.TestCase):
    def setUp(self):
        clock = patch("signalloft.util.now", return_value=dt.datetime(2026, 12, 31, 23, 58, tzinfo=util.TZ))
        clock.start()
        self.addCleanup(clock.stop)

    def test_explicit_headers_and_beijing_rollover(self):
        instant = int(dt.datetime(2027, 1, 1, 16, 10, tzinfo=dt.timezone.utc).timestamp())
        for headers in (
            {"Subscription-Userinfo": f"upload=1; reset_at={instant}; expire=0"},
            {"Subscription-Reset": str(1000 * instant)},
            {"subscription-reset-at": "2027-01-01T16:10:00Z"},
            {"subscription-userinfo": "next_reset_date=2027-1-2"},
            {"subscription-reset-days": "2"},
        ):
            with self.subTest(headers=headers):
                self.assertEqual(quota.detect(headers, []), "2027-01-02")

    def test_countdown_before_deduplication(self):
        row = "trojan://example@demo.invalid:443#"
        data = base64.b64encode((row + "JP\n" + row + "距离下次流量重置还剩：2 天").encode()).decode()
        parsed = subscriptions.parse({"id": "test", "label": "示例"}, data, {})
        self.assertEqual(parsed["reset_date"], "2027-01-02")
        self.assertEqual(len(parsed["nodes"]), 1)
        self.assertEqual(len(parsed["skipped"]), 1)
        self.assertEqual(parsed["usage"], {})

    def test_ambiguous_unsupported_or_stale(self):
        for names in (["流量重置：2026-12-31"], ["流量重置：2027-02-29"], ["下次重置：0 天"],
                      ["下次重置：1 天", "流量重置：2027-01-03"], ["到期时间：2027-01-02", "日本 Reset 3d"],
                      ["距离到期 2 天"], [None, [], "US-Reset-2027-01-02"]):
            headers = {"subscription-userinfo": "expire=1800000000; reset=13", "Profile-Update-Interval": "2"}
            self.assertIsNone(quota.detect(headers, names))
        self.assertIsNone(quota.detect({"subscription-reset-days": "3"}, ["下次重置：1 天"]))
        self.assertEqual(quota.detect({}, ["🔄 流量重置：2027/1/3"]), "2027-01-03")

    def test_closed_rule_schema(self):
        for rule in [None, {}, {"mode": "month", "day": True}, {"mode": "month", "day": 32},
                     {"mode": "auto", "day": 3}, {"mode": "never", "url": "x"}, {"mode": "unset", "x": 0},
                     {"mode": "cycle", "anchor": "2026-02-29", "interval": 30},
                     {"mode": "cycle", "anchor": "2026-02-01", "interval": 0},
                     {"mode": "cycle", "anchor": "2026-02-01", "interval": 9.1},
                     {"mode": "cycle", "anchor": "2026-02-01", "interval": 2**63}]:
            with self.subTest(rule=rule), self.assertRaises(ValueError):
                quota.validate(rule)
        for mode in ("auto", "never", "unset"):
            self.assertEqual(quota.validate({"mode": mode}), {"mode": mode})
        self.assertEqual(quota.rule_for({}), {"mode": "auto"})
        self.assertEqual(quota.rule_for({"reset_rule": {}}), {"mode": "unset"})
