import unittest

from match_lifecycle import MatchLifecycleDetector, match_signal


class MatchLifecycleTests(unittest.TestCase):
    def test_warmup_is_a_match_start_signal(self):
        self.assertEqual(match_signal("WARMING UP"), ("start", "WARMING UP"))

    def test_active_hud_can_recover_start_after_warmup_was_missed(self):
        detector = MatchLifecycleDetector()
        self.assertIsNone(detector.observe("GULAG TIMER 00:30"))
        self.assertIsNone(detector.observe("BUY STATION"))
        event = detector.observe("GULAG")
        self.assertEqual(event.event, "started")
        self.assertTrue(detector.in_match)

    def test_start_requires_multiple_samples(self):
        detector = MatchLifecycleDetector()
        self.assertIsNone(detector.observe("WARMING UP"))
        self.assertIsNone(detector.observe("WARMING UP"))
        self.assertEqual(detector.observe("WARMING UP").event, "started")

    def test_end_requires_repeated_result_screen_signal(self):
        detector = MatchLifecycleDetector()
        detector.force_start()
        self.assertIsNone(detector.observe("WARZONE VICTORY"))
        self.assertIsNone(detector.observe("WARZONE VICTORY"))
        event = detector.observe("WARZONE VICTORY")
        self.assertEqual(event.event, "ended")
        self.assertFalse(detector.in_match)

    def test_transient_end_signal_does_not_stop_recording(self):
        detector = MatchLifecycleDetector()
        detector.force_start()
        detector.observe("WARZONE VICTORY")
        detector.observe("BUY STATION")
        detector.observe("BUY STATION")
        self.assertTrue(detector.in_match)

    def test_enemy_squad_eliminated_is_not_a_match_start_or_end(self):
        self.assertEqual(match_signal("SQUAD ELIMINATED"), (None, None))
        detector = MatchLifecycleDetector()
        for _ in range(5):
            self.assertIsNone(detector.observe("SQUAD ELIMINATED"))
        self.assertFalse(detector.in_match)

    def test_own_squad_eliminated_is_a_match_end(self):
        self.assertEqual(
            match_signal("YOUR SQUAD WAS ELIMINATED"),
            ("end", "YOUR SQUAD WAS ELIMINATED"),
        )

    def test_scoreboard_gulag_timer_does_not_start_a_match(self):
        text = "MATCH STATUS SCOREBOARD GULAG TIMER CIRCLE TIMER LEGEND"
        self.assertEqual(match_signal(text), (None, None))
        detector = MatchLifecycleDetector()
        for _ in range(5):
            self.assertIsNone(detector.observe(text))
        self.assertFalse(detector.in_match)

    def test_return_to_lobby_button_alone_does_not_end_a_match(self):
        self.assertEqual(match_signal("RETURN TO LOBBY"), (None, None))
        detector = MatchLifecycleDetector()
        detector.force_start()
        for _ in range(5):
            self.assertIsNone(detector.observe("RETURN TO LOBBY"))
        self.assertTrue(detector.in_match)

    def test_warzone_home_menu_is_a_match_end_signal(self):
        menu = """
        WARZONE
        DAILY CHALLENGES
        Get 5 kills moving COMPLETE
        ALL CHALLENGES
        PARTY
        31 ONLINE
        View All Friends
        OPEN ALL SUMMARY
        """
        self.assertEqual(match_signal(menu), ("end", "WARZONE MAIN MENU"))
        detector = MatchLifecycleDetector()
        detector.force_start()
        self.assertIsNone(detector.observe(menu))
        self.assertIsNone(detector.observe(menu))
        event = detector.observe(menu)
        self.assertEqual(event.event, "ended")
        self.assertEqual(event.signal, "WARZONE MAIN MENU")
        self.assertFalse(detector.in_match)

    def test_waiting_party_in_game_is_not_the_warzone_home_menu(self):
        text = "WAITING PARTY IN-GAME FOR 4:16 CONNECTING"
        self.assertEqual(match_signal(text), (None, None))
        detector = MatchLifecycleDetector()
        detector.force_start()
        for _ in range(5):
            self.assertIsNone(detector.observe(text))
        self.assertTrue(detector.in_match)

    def test_partial_challenge_menu_without_social_panel_is_not_match_end(self):
        text = "WARZONE DAILY CHALLENGES ALL CHALLENGES"
        self.assertEqual(match_signal(text), (None, None))
        detector = MatchLifecycleDetector()
        detector.force_start()
        for _ in range(5):
            self.assertIsNone(detector.observe(text))
        self.assertTrue(detector.in_match)

    def test_map_and_menu_terms_alone_do_not_start_or_end_a_match(self):
        detector = MatchLifecycleDetector()
        for text in ("MATCH STATUS SCOREBOARD", "LOBBY", "ELIMINATED", ""):
            self.assertIsNone(detector.observe(text))
        self.assertFalse(detector.in_match)

    def test_manual_overrides_reset_confirmation_windows(self):
        detector = MatchLifecycleDetector()
        detector.observe("WARMING UP")
        started = detector.force_start("BOTÃO")
        self.assertEqual(started.signal, "BOTÃO")
        ended = detector.force_end("BOTÃO")
        self.assertEqual(ended.event, "ended")
        self.assertFalse(detector.in_match)


if __name__ == "__main__":
    unittest.main()
