import unittest
from pathlib import Path

from auto_highlights import Frame, Pick, merge_overlaps, validate


class AutoHighlightsTests(unittest.TestCase):
    def setUp(self):
        self.source = Path("D:/OBS/Backtrack sample.mp4")
        self.frames = [
            Frame("F0001", 0.0, Path("f1.jpg")),
            Frame("F0002", 2.0, Path("f2.jpg")),
            Frame("F0003", 4.0, Path("f3.jpg")),
        ]

    def test_validate_maps_exact_frame_id_and_bounds_segment(self):
        data = {"highlights": [{
            "frame_id": "F0002", "category": "double_kill", "score": 5,
            "reason": "Dupla eliminação visível.", "visible_evidence": "DOUBLE KILL no HUD."
        }]}
        picks = validate(data, self.frames, self.source, 58, 6, 6, 3, True)
        self.assertEqual(len(picks), 1)
        self.assertEqual(picks[0].seconds, 2)
        self.assertEqual(picks[0].start, 0)
        self.assertEqual(picks[0].end, 8)
        self.assertTrue(picks[0].audio)

    def test_validate_discards_unknown_frame_low_score_and_unknown_category(self):
        data = {"highlights": [
            {"frame_id": "F9999", "category": "double_kill", "score": 5, "reason": "x", "visible_evidence": "x"},
            {"frame_id": "F0001", "category": "unknown", "score": 5, "reason": "x", "visible_evidence": "x"},
            {"frame_id": "F0003", "category": "enemy_downed", "score": 2, "reason": "x", "visible_evidence": "x"},
        ]}
        self.assertEqual(validate(data, self.frames, self.source, 58, 6, 6, 3, True), [])

    def test_validate_respects_minimum_score_and_audio(self):
        data = {"highlights": [{
            "frame_id": "F0002", "category": "elimination", "score": 3,
            "reason": "Eliminação visível.", "visible_evidence": "Notificação HUD."
        }]}
        self.assertEqual(validate(data, self.frames, self.source, 58, 6, 6, 4, False), [])
        picks = validate(data, self.frames, self.source, 58, 6, 6, 3, False)
        self.assertEqual(len(picks), 1)
        self.assertFalse(picks[0].audio)

    def test_merge_overlapping_picks_and_keep_highest_priority(self):
        first = Pick(self.source, "F0002", 10, "elimination", 3, "Kill", "HUD", 4, 16, True)
        second = Pick(self.source, "F0003", 12, "double_kill", 4, "Double Kill", "HUD text", 6, 18, True)
        result = merge_overlaps([first, second])
        self.assertEqual(len(result), 1)
        self.assertEqual((result[0].start, result[0].end), (4, 18))
        self.assertEqual(result[0].category, "double_kill")
        self.assertEqual(result[0].score, 4)

    def test_different_source_files_are_not_merged(self):
        first = Pick(self.source, "F0002", 10, "elimination", 3, "Kill", "HUD", 4, 16, True)
        other = Pick(Path("D:/OBS/other.mp4"), "F0003", 12, "double_kill", 4, "Double Kill", "HUD", 6, 18, True)
        self.assertEqual(len(merge_overlaps([first, other])), 2)


if __name__ == "__main__":
    unittest.main()
