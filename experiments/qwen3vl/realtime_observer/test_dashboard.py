import unittest

from dashboard import CATEGORY_STYLE, parse_dashboard_line


class DashboardProtocolTests(unittest.TestCase):
    def test_ready_message_parses_json_payload(self):
        marker, payload = parse_dashboard_line(
            '[DASHBOARD_READY] {"observer":true,"backtrack":true,"recording":false}'
        )
        self.assertEqual(marker, "DASHBOARD_READY")
        self.assertTrue(payload["observer"])
        self.assertTrue(payload["backtrack"])
        self.assertFalse(payload["recording"])

    def test_event_message_parses_category_and_summary(self):
        marker, payload = parse_dashboard_line(
            '[DASHBOARD_EVENT] {"category":"enemy_downed","summary":"Derrube observado"}'
        )
        self.assertEqual(marker, "DASHBOARD_EVENT")
        self.assertEqual(payload["category"], "enemy_downed")
        self.assertEqual(payload["summary"], "Derrube observado")

    def test_unknown_marker_is_ignored(self):
        self.assertIsNone(parse_dashboard_line('[OTHER_EVENT] {"ok":true}'))

    def test_invalid_json_is_ignored(self):
        self.assertIsNone(parse_dashboard_line("[DASHBOARD_STATUS] {invalid"))

    def test_non_object_json_is_ignored(self):
        self.assertIsNone(parse_dashboard_line("[DASHBOARD_STATUS] []"))

    def test_down_and_elimination_have_distinct_cards(self):
        down_title = CATEGORY_STYLE["enemy_downed"][0]
        kill_title = CATEGORY_STYLE["elimination"][0]
        self.assertIn("DOWN", down_title)
        self.assertIn("ELIMINATION", kill_title)
        self.assertNotEqual(down_title, kill_title)


if __name__ == "__main__":
    unittest.main()
