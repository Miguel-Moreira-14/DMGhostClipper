import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import warzone_hud_scan


class WarzoneHudScanTests(unittest.TestCase):
    def test_killfeed_roi_scales_to_expected_top_right_area(self):
        self.assertEqual(
            warzone_hud_scan.crop_box(1920, 1080, warzone_hud_scan.REGIONS["killfeed_top_right"]),
            (1056, 22, 1920, 464),
        )

    def test_center_kill_card_roi_is_clamped_inside_frame(self):
        left, top, right, bottom = warzone_hud_scan.crop_box(
            1920, 1080, warzone_hud_scan.REGIONS["center_kill_card"]
        )
        self.assertGreaterEqual(left, 0)
        self.assertGreaterEqual(top, 0)
        self.assertLessEqual(right, 1920)
        self.assertLessEqual(bottom, 1080)
        self.assertLess(left, right)
        self.assertLess(top, bottom)

    def test_event_hint_recognizes_new_warzone_kill_card(self):
        self.assertTrue(warzone_hud_scan.EVENT_HINT.search("EnemyName 4TH KILL"))
        self.assertTrue(warzone_hud_scan.EVENT_HINT.search("ENEMY DOWNED EnemyName"))

    def test_event_hint_recognizes_killfeed_and_death_context(self):
        self.assertTrue(warzone_hud_scan.EVENT_HINT.search("KILLED BY EnemyName"))
        self.assertTrue(warzone_hud_scan.EVENT_HINT.search("DOUBLE KILL"))

    def test_event_hint_does_not_match_unrelated_text(self):
        self.assertIsNone(warzone_hud_scan.EVENT_HINT.search("VERDANSK STADIUM SAFE AREA"))

    def test_normalize_preserves_words_and_collapses_whitespace(self):
        self.assertEqual(
            warzone_hud_scan.normalize("  Enemy   Downed\nPlayer "),
            "ENEMY DOWNED PLAYER",
        )


if __name__ == "__main__":
    unittest.main()
