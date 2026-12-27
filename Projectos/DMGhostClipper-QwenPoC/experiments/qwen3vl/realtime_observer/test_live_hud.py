import unittest
from concurrent.futures import Future
from unittest.mock import Mock, patch

from hud038.live import LiveHUD
from kill_sequences import KillSequenceTracker
from obs_identity import local_response
from obs_ws import ObsWebSocketError


class LiveBacktrackTests(unittest.TestCase):
    def test_multiple_variants_one_frame(self):
        reader = LiveHUD(None, "")
        for t in (0, .25, .5):
            self.assertIsNone(reader.resolve(t, b"same", {1}, 1, True, ""))
        self.assertEqual(reader.resolve(.75, b"next", {1}, 1, True, "")[:2], (1, 0))

    def test_counter_alone_cannot_create_kills(self):
        reader = LiveHUD(None, "")
        for i, n in enumerate((0, 0, 1, 1, 1, 1, 2, 2, 2, 2)):
            self.assertIsNone(reader.resolve(i/4, i, set(), n, False, ""))

    def test_counter_resolves_multiple_ocr_options(self):
        reader = LiveHUD(None, "")
        reader.high = 9
        self.assertIsNone(reader.resolve(1, 1, {18, 10}, 10, True, ""))
        self.assertEqual(reader.resolve(1.25, 2, {18}, 10, True, ""), (10, 1, "hud_counter"))

    def test_async_review_rejected_after_reset(self):
        pool = Mock()
        pending = pool.submit.return_value = Future()
        reader = LiveHUD(pool, "qwen3-vl:4b-instruct")
        reader.resolve(0, 1, {1, 21}, None, True, "crop")
        reader.reset()
        pending.set_result(1)
        self.assertIsNone(reader.resolve(1, 2, set(), None, False, ""))

    def test_qwen_must_agree_with_visible_evidence(self):
        for result in (1, 99):
            pool = Mock()
            pending = pool.submit.return_value = Future()
            reader = LiveHUD(pool, "qwen3-vl:4b-instruct")
            reader.resolve(1, 1, {1, 21}, None, True, "crop")
            pending.set_result(result)
            answer = reader.resolve(1.5, 2, set(), None, False, "")
            self.assertEqual(answer, (1, 1, "hud_qwen") if result == 1 else None)

    def test_rapid_kills_grouped_by_original_times(self):
        tracker = KillSequenceTracker(gap_seconds=10)
        reader = LiveHUD(None, "")
        for n, t in enumerate([1, 4, 13.75], 1):
            reader.resolve(t, t, {n}, n, True, "")
            number, first, source = reader.resolve(t+.25, t+.25, {n}, n, True, "")
            tracker.add_kill(dict(event_id=str(n), kill_ordinal=number, signals=["ordinal_kill"],
                                  first_seen_monotonic=first, decision_source=source),
                             dict(category="elimination", decision="save_clip"))
        self.assertIsNone(tracker.flush(23))
        self.assertEqual(tracker.flush(24)["clip_category"], "triple_kill")

    def test_unverified_peer_cannot_use_config(self):
        with patch("obs_identity.obs_peer", return_value=False), patch("obs_identity.Path.read_text") as read:
            with self.assertRaises(ObsWebSocketError):
                local_response(None, "salt", "challenge")
            read.assert_not_called()

    def test_isolated_counter_review(self):
        for result in (1, 2, None):
            pool = Mock()
            pending = pool.submit.return_value = Future()
            hud = LiveHUD(pool, "qwen")
            with patch("hud038.live.upper_counter", side_effect=[0]*4+[1]*6):
                import base64
                data = {"valid":False, "skull":base64.b64encode(bytes(18000))}
                for i in range(8):
                    self.assertIsNone(hud.feed(i/4,i,data,"",[]))
                self.assertEqual(pool.submit.call_args.args[0].__name__, "review_counter")
                pending.set_result(result)
                answer = hud.feed(2,8,data,"",[])
                self.assertEqual(answer, (1, 1, "counter_qwen") if result==1 else None)
                self.assertIsNone(hud.feed(2.25,9,data,"",[]))

    def test_spectator_and_counter_jump_are_not_kills(self):
        pool = Mock()
        hud = LiveHUD(pool,"qwen")
        rejected=pool.submit.return_value=Future()
        rejected.set_result(None)
        for i,n in enumerate([0]*4+[3]*5):
            self.assertIsNone(hud.resolve(i/4,i,set(),n,False,"",bytes(18000)))
        pool.submit.reset_mock()
        for i in range(10,18):
            hud.feed(i/4,i,{},"SPECTATING",[])
        for i in range(25,33):
            self.assertIsNone(hud.resolve(i/4,i,set(),4,False,"",bytes(18000)))
        pool.submit.assert_not_called()

    def test_released_from_gulag(self):
        pool = Mock()
        pending = pool.submit.return_value = Future()
        hud = LiveHUD(pool,"qwen")
        for i in range(4):
            hud.resolve(i/4,i,set(),0,False,"",bytes(18000))
        hud.feed(4,4,{},"KILLCAM",[])
        hud.feed(12,5,{},"GULAG",[])
        hud.feed(24,6,{},"RELEASED REDEPLOYING",[])
        hud.feed(24.5,20,{},"RELEASED REDEPLOYING",[])
        for i in range(4):
            hud.resolve(27+i/4,7+i,set(),1,False,"",bytes(18000))
        pending.set_result(1)
        self.assertEqual(hud.resolve(28,11,set(),1,False,"",bytes(18000)),(1,27,"counter_qwen"))

    def test_summary_and_missing_end(self):
        from match_lifecycle import MatchLifecycleDetector
        h = MatchLifecycleDetector()
        for t, text, event in [(0,"DEPLOYMENT WILL BEGIN","started"),
                               (160,"DEPLOYMENT WILL BEGIN","restarted"),
                               (170,"KILLS 1.80 EID RATIO DAMAGE CONTRACTS","ended")]:
            self.assertIsNone(h.observe_backtrack(text,t,b"a"))
            self.assertEqual(h.observe_backtrack(text,t+.5,b"b").event,event)
        self.assertFalse(h.in_match)

    def test_slow_counter_review_keeps_original_time(self):
        pool = Mock()
        pending = pool.submit.return_value = Future()
        hud = LiveHUD(pool, "qwen")
        for i in range(36):
            hud.resolve(i/4,i,set(),int(i>=4),False,"",bytes(18000))
        self.assertTrue(hud.pending_before(1))
        self.assertFalse(hud.pending_before(.9))
        pending.set_result(1)
        self.assertEqual(hud.resolve(9,36,set(),1,False,"",bytes(18000)),(1,1,"counter_qwen"))
        self.assertFalse(hud.pending_before(10))

    def test_return_requires_personal_evidence_and_counter_review(self):
        for count, reply in [(16,16),(16,19),(15,15),(17,17)]:
            pool = Mock()
            future = pool.submit.return_value = Future()
            hud = LiveHUD(pool,"qwen")
            hud.high = 15
            hud.last_counter = (15, 1)
            with patch("hud038.live.upper_counter", return_value=count):
                import base64
                data = {"skull":base64.b64encode(bytes(18000))}
                for key, text in [(2,"KILLED BY"),(3,"SPECTATING"),(6,""),
                                  (7,"TEAMMATE REDEPLOYING"),(8,"DEPLOY PARACHUTE"),
                                  (9,"NEXT PLAYER"),(10,"REDEPLOYING BROUGHT YOU BACK")]:
                    self.assertIsNone(hud.feed(key,key,data,text,["16TH KILL"]))
                hud.feed(10.3,10,data,"REDEPLOYING BROUGHT YOU BACK",[])
                self.assertTrue(hud.away)
                pool.submit.assert_not_called()
                for i in range(4):
                    self.assertIsNone(hud.feed(11+i/4,11+i,data,"REDEPLOYING BROUGHT YOU BACK",[]))
                self.assertFalse(hud.away)
                future.set_result(reply)
                got = hud.feed(12,21,data,"",[])
                self.assertEqual(got,(16,11,"counter_qwen") if count==reply==16 else None)
                self.assertIsNone(hud.feed(13,22,data,"",[]))

    def test_no_late_proof_during_spectating(self):
        pool = Mock()
        future = pool.submit.return_value = Future()
        hud = LiveHUD(pool,"qwen")
        hud.resolve(0,0,{1},None,True,"crop")
        hud.feed(1,1,{},"KILLCAM",[])
        future.set_result(1)
        for t in (3,4,7,30,51):
            self.assertIsNone(hud.feed(t,t,{},"",["1ST KILL"]))
        self.assertEqual(hud.high,0)
        hud.reset()
        self.assertFalse(hud.away)
        self.assertIsNone(hud.before_death)

    def test_warmup_and_gulag_queue(self):
        hud = LiveHUD(None,None)
        for t,text in enumerate(["KILLED BY", "KILLCAM", "CHOOSE LANDING ZONE"]):
            hud.feed(t,t,{},text,[])
        self.assertFalse(hud.away)
        for t,text in enumerate(["KILLED BY","GULAG MATCH NEXT","GULAG MATCH NEXT",
                                 "GULAG MATCH PREPARE TO FIGHT","SPECTATING GULAG MATCH",
                                 "PREPARETOFIGHT", "GULAG MATCH", "GULAG MATCH"],10):
            hud.feed(t,t,{},text,[])
            self.assertTrue(hud.away)
        hud.feed(18,18,{},"GULAG MATCH",[])
        self.assertFalse(hud.away)

    def test_lobby_gulag_challenge_is_not_a_match(self):
        from match_lifecycle import MatchLifecycleDetector
        h = MatchLifecycleDetector()
        for i in range(5):
            self.assertIsNone(h.observe_backtrack("WIN 100 GULAG MATCHES",i,bytes([i])))
        self.assertFalse(h.in_match)

    def test_only_corroborated_rise_before_death(self):
        for glyphs, mode, expected in [
            ([5,6,6,6],"KILLED BY",6), ([5,6,None,6],"KILLCAM",6),
            ([5,6,None,None],"KILLED BY",5), ([5,6,7,6],"KILLED BY",5),
            ([5,6,6,6],"SPECTATING",5), ([5,6,6,6],"NEXT PLAYER",5),
        ]:
            hud=LiveHUD(None,None)
            hud.high=5
            with patch("hud038.live.upper_counter",side_effect=glyphs):
                for i,n in enumerate([5,6,6,6]):
                    data={"full":[dict(x=1859/1920,y=70/1080,t=str(n))]}
                    self.assertIsNone(hud.feed(i/4,i,data,"ENEMY DOWNED",[]))
                result=hud.feed(1,4,{},mode,[])
                self.assertEqual(hud.high,expected)
                self.assertEqual(result,(6,.25,"counter_before_death") if expected==6 else None)
                self.assertIsNone(hud.feed(2,5,{},mode,[]))

    def test_repeated_frame_or_stale_counter_is_not_a_kill(self):
        for keys,at in [([1,2,2,2],1),([1,2,3,4],5)]:
            hud=LiveHUD(None,None)
            with patch("hud038.live.upper_counter",side_effect=[0,1,1,1]):
                for i,key in enumerate(keys):
                    data={"full":[dict(x=1859/1920,y=70/1080,t=str(int(i>0)))]}
                    hud.feed(i/4,key,data,"",[])
                self.assertIsNone(hud.feed(at,5,{},"KILLED BY",[]))

    def test_bad_ordinal_cannot_raise_high_watermark(self):
        reader=LiveHUD(None,None)
        reader.high=19
        for i in range(5):
            self.assertIsNone(reader.resolve(i/4,i,{28},None,True,""))
        reader.resolve(2,8,{20},20,True,"")
        self.assertEqual(reader.resolve(2.25,9,{20},20,True,"")[0],20)

    def test_short_middle_banner(self):
        reader=LiveHUD(None,None)
        reader.high=1
        self.assertIsNone(reader.resolve(1,1,{2},2,True,""))
        self.assertEqual(reader.resolve(1.25,2,{3},3,True,""),(2,1,"rapid_hud"))
        self.assertEqual(reader.resolve(1.5,3,{3},3,True,""),(3,1.25,"hud_counter"))

    def test_jump_needs_qwen_and_skull(self):
        for result in (20,28,None):
            pool=Mock()
            future=pool.submit.return_value=Future()
            reader=LiveHUD(pool,"qwen")
            reader.high=18
            for i in range(3):
                self.assertIsNone(reader.resolve(i/4,i,{28},20,True,"",bytes(18000)))
            future.set_result(result)
            answer=reader.resolve(1,4,set(),20,False,"")
            self.assertEqual(answer,(20,0,"jump_qwen") if result==20 else None)

    def test_confirmed_grouped_counter_rises(self):
        for size,label in [(3,"TRIPLE KILL"),(2,"DOUBLE KILL"),(3,"DOUBLE KILL"),(3,"")]:
            pool=Mock()
            future=pool.submit.return_value=Future()
            hud=LiveHUD(pool,"qwen")
            hud.high=2
            with patch("hud038.live.upper_counter",side_effect=[2]*4+[2+size]*40):
                import base64
                data={"valid":False,"skull":base64.b64encode(bytes(18000))}
                hits=[]
                for i in range(40):
                    if i==8:future.set_result(2+size)
                    result=hud.feed(i/4,i,data,label if i in (22,23) else "",[])
                    if result:hits.extend(hud.batch+[result])
                correct = (size,label) in [(3,"TRIPLE KILL"),(2,"DOUBLE KILL")]
                self.assertEqual([x[0] for x in hits], list(range(3,3+size)) if correct else [2+size])

    def test_triple_after_missing_counter_samples(self):
        for continuous in (False, True):
            pool=Mock()
            future=pool.submit.return_value=Future()
            hud=LiveHUD(pool,"qwen")
            hud.high=6
            hud.continuous_high=continuous
            hits=[]
            for i in range(40):
                if i==8:future.set_result(9)
                if i in (22,23):
                    hud.medals.append((i/4,i,3))
                result=hud.resolve(i/4,i,set(),9,i==0,"",bytes(18000))
                if result:hits.extend(hud.batch+[result])
            self.assertEqual([x[0] for x in hits],[7,8,9] if continuous else [9])

    def test_skipped_total_does_not_block_next_rise(self):
        pool=Mock()
        future=pool.submit.return_value=Future()
        hud=LiveHUD(pool,"qwen")
        hud.high=5
        for i in range(8):
            hud.resolve(i/4,i,set(),8 if i<4 else 9,False,"",bytes(18000))
        future.set_result(9)
        self.assertEqual(hud.resolve(2,8,set(),9,False,"",bytes(18000))[0],9)
        self.assertEqual(hud.batch,[])
