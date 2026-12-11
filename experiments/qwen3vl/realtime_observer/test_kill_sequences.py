import unittest

from kill_sequences import (
    KillSequenceTracker,
    has_individual_kill_signal,
    is_individual_elimination,
    is_sequence_modifier,
)


def candidate(event_id, observed_at, monotonic, signals=None):
    return {
        "event_id": event_id,
        "observed_at": observed_at,
        "elapsed_seconds": monotonic,
        "first_seen_monotonic": monotonic,
        "last_seen_monotonic": monotonic + 0.25,
        "signals": list(signals or ["enemy_killed"]),
        "decision_source": "hud_ocr",
    }


def kill_result():
    return {
        "decision": "save_clip",
        "category": "elimination",
        "event_summary": "Eliminação individual detetada.",
    }


class KillSequenceTrackerTests(unittest.TestCase):
    def test_two_kills_in_two_seconds_produce_one_double_kill_clip(self):
        tracker = KillSequenceTracker(gap_seconds=5)
        self.assertIsNone(tracker.add_kill(candidate("K1", "T313", 313), kill_result()))
        self.assertIsNone(tracker.add_kill(candidate("K2", "T315", 315), kill_result()))

        self.assertEqual(tracker.active_event_count, 2)
        self.assertEqual(tracker.active_event_ids, ["K1", "K2"])
        self.assertIsNone(tracker.flush(320.25))  # Exactly five seconds remains eligible.
        sequence = tracker.flush(320.251)

        self.assertEqual(sequence["record_type"], "sequence")
        self.assertEqual(sequence["category"], "double_kill")
        self.assertEqual(sequence["event_count"], 2)
        self.assertEqual(sequence["event_ids"], ["K1", "K2"])
        self.assertEqual(sequence["clip_id"], sequence["clip_id"])
        self.assertEqual(sequence["start_seconds"], 313)
        self.assertEqual(sequence["end_seconds"], 315)
        self.assertEqual(tracker.active_event_count, 0)

    def test_exact_five_second_gap_is_inclusive(self):
        tracker = KillSequenceTracker()
        tracker.add_kill(candidate("K1", "T1", 1), kill_result())
        closed = tracker.add_kill(candidate("K2", "T6", 6), kill_result())
        self.assertIsNone(closed)
        sequence = tracker.close_now()
        self.assertEqual(sequence["category"], "double_kill")
        self.assertEqual(sequence["event_ids"], ["K1", "K2"])

    def test_gap_over_five_seconds_splits_into_two_individual_clips(self):
        tracker = KillSequenceTracker()
        tracker.add_kill(candidate("K1", "T10", 10), kill_result())
        first = tracker.add_kill(candidate("K2", "T15.01", 15.01), kill_result())
        second = tracker.close_now()

        self.assertEqual(first["record_type"], "elimination_clip")
        self.assertEqual(first["category"], "elimination")
        self.assertEqual(first["event_ids"], ["K1"])
        self.assertEqual(second["record_type"], "elimination_clip")
        self.assertEqual(second["event_ids"], ["K2"])

    def test_lone_elimination_is_preserved_as_a_single_clip(self):
        tracker = KillSequenceTracker()
        tracker.add_kill(candidate("K1", "T1", 1), kill_result())
        self.assertIsNone(tracker.flush(6.25))
        clip = tracker.flush(6.251)
        self.assertEqual(clip["record_type"], "elimination_clip")
        self.assertIsNone(clip["sequence_id"])
        self.assertEqual(clip["event_count"], 1)

    def test_triple_quad_and_five_plus_sequences_keep_all_kills(self):
        cases = [
            ([0, 1, 5], "triple_kill", 3),
            ([0, 1, 2, 4], "quad_kill", 4),
            ([0, 1, 2, 3, 5], "multi_kill", 5),
        ]
        for times, expected, count in cases:
            with self.subTest(expected=expected):
                tracker = KillSequenceTracker()
                for index, timestamp in enumerate(times):
                    tracker.add_kill(
                        candidate(f"K{index+1}", f"T{timestamp}", timestamp),
                        kill_result(),
                    )
                sequence = tracker.close_now()
                self.assertEqual(sequence["category"], expected)
                self.assertEqual(sequence["event_count"], count)
                self.assertEqual(len(sequence["event_ids"]), count)

    def test_double_kill_banner_is_a_modifier_not_a_kill(self):
        tracker = KillSequenceTracker()
        modifier = {
            "decision": "save_clip",
            "category": "double_kill",
            "event_summary": "Banner Double Kill.",
        }
        self.assertTrue(is_sequence_modifier(modifier))
        self.assertFalse(is_individual_elimination(modifier))
        attached = tracker.add_modifier(
            candidate("M1", "T100", 100, ["double_kill"]), modifier
        )
        self.assertFalse(attached)
        self.assertEqual(tracker.active_event_count, 0)
        self.assertIsNone(tracker.close_now())

        tracker.add_kill(candidate("K1", "T101", 101), kill_result())
        # The banner occurred one second before the kill, so it remains supporting metadata.
        sequence = tracker.close_now()
        self.assertEqual(sequence["event_count"], 1)
        self.assertEqual(sequence["modifiers"][0]["category"], "double_kill")

    def test_banner_and_individual_toast_in_same_candidate_are_distinct_concepts(self):
        item = candidate("K1", "T1", 1, ["enemy_killed", "double_kill"])
        self.assertTrue(has_individual_kill_signal(item))
        self.assertTrue(is_individual_elimination(kill_result()))
        self.assertTrue(is_sequence_modifier({
            "decision": "save_clip", "category": "triple_kill"
        }))

    def test_repeated_event_id_does_not_duplicate_or_extend_sequence(self):
        tracker = KillSequenceTracker()
        first = candidate("K1", "T1", 1)
        tracker.add_kill(first, kill_result())
        due_at = tracker.due_at
        tracker.add_kill(candidate("K1", "T1-repeat", 1.5), kill_result())
        self.assertEqual(tracker.active_event_count, 1)
        self.assertEqual(tracker.active_event_ids, ["K1"])
        self.assertEqual(tracker.due_at, due_at)

    def test_reset_prevents_cross_source_sequence_merging(self):
        tracker = KillSequenceTracker()
        tracker.add_kill(candidate("K1", "T10", 10), kill_result())
        tracker.reset()
        tracker.add_kill(candidate("K2", "T12", 12), kill_result())
        clip = tracker.close_now()
        self.assertEqual(clip["record_type"], "elimination_clip")
        self.assertEqual(clip["event_ids"], ["K2"])


if __name__ == "__main__":
    unittest.main()
