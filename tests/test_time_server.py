import unittest

from tests.support import spawn, tool_names


class TimeServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = spawn("servers.time_server")

    @classmethod
    def tearDownClass(cls):
        cls.client.close()

    def test_tool_surface(self):
        self.assertEqual(tool_names(self.client), ["add_time", "convert_time", "now", "time_diff"])

    def test_now_defaults_to_utc(self):
        payload = self.client.call_json("now", {})
        self.assertEqual(payload["timezone"], "UTC")
        self.assertRegex(payload["date"], r"^\d{4}-\d{2}-\d{2}$")

    def test_now_in_cairo(self):
        payload = self.client.call_json("now", {"timezone": "Africa/Cairo"})
        self.assertIn("Cairo", payload["timezone"])
        self.assertIn(payload["utc_offset"], {"+0200", "+0300"})

    def test_convert_time(self):
        payload = self.client.call_json(
            "convert_time",
            {"timestamp": "2026-01-15 09:00", "from_timezone": "Africa/Cairo", "to_timezone": "America/New_York"},
        )
        self.assertEqual(payload["to"]["date"], "2026-01-15")
        self.assertEqual(payload["to"]["time"], "02:00:00")
        self.assertEqual(payload["to"]["weekday"], "Thursday")

    def test_add_time_across_midnight(self):
        payload = self.client.call_json("add_time", {"timestamp": "2026-03-01T22:30:00", "hours": 3})
        self.assertEqual(payload["result"]["date"], "2026-03-02")
        self.assertEqual(payload["result"]["time"], "01:30:00")

    def test_time_diff(self):
        payload = self.client.call_json(
            "time_diff", {"start": "2026-01-01T00:00:00", "end": "2026-01-02T06:30:00"}
        )
        self.assertEqual(payload["total_seconds"], 109800)
        self.assertEqual(payload["human"], "1d 6h 30m 0s")

    def test_unknown_zone_is_an_error(self):
        result = self.client.call_tool("now", {"timezone": "Mars/Olympus"})
        self.assertTrue(result["isError"])
        self.assertIn("unknown time zone", result["content"][0]["text"])


if __name__ == "__main__":
    unittest.main()
