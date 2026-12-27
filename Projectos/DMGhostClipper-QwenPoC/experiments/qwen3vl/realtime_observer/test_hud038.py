import io
import tempfile
import time
import unittest
from contextlib import ExitStack, redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

import observer
from hud038.hud import Timeline
from match_lifecycle import MatchLifecycleDetector
from match_recording import match_output


class Observer038(unittest.TestCase):
    def test_modes(self):
        self.assertEqual(observer.initial_mode(True, False), 'backtrack')
        self.assertEqual(observer.initial_mode(True, False, False), 'full')
        self.assertEqual(observer.initial_mode(True, False, True), 'backtrack')
        self.assertEqual(observer.initial_mode(False, False, True), 'off')
        self.assertEqual(observer.initial_mode(True, True), 'backtrack')
        self.assertEqual(observer.initial_mode(False, False), 'off')

    def test_repeated_matches(self):
        detector = MatchLifecycleDetector()
        for start, end in [('CHOOSE LANDING ZONE', 'PLAY AGAIN'),
                           ('ZONA DE ATERRISSAGEM', 'JOGAR NOVAMENTE')]:
            for i in range(4):
                self.assertIsNone(detector.observe_frame(start + ' CANCEL', i, bytes([i])))
            self.assertIsNone(detector.observe_frame(start, 5, b'a'))
            self.assertIsNone(detector.observe_frame(start, 5.25, b'a'))
            self.assertEqual(detector.observe_frame(start, 5.5, b'b').event, 'started')
            self.assertIsNone(detector.observe_frame(end, 30, b'a'))
            self.assertEqual(detector.observe_frame(end, 30.25, b'b').event, 'ended')

    def test_results_before_scoreboard_exclusion(self):
        h = MatchLifecycleDetector()
        for result in ('DISMISS CONNECTING DRILL INSTRU SKIP',
                       'SEARCHING FOR A HATCH CANCEL',
                       'AAR SUMMARY YOUR SQUAD CANCEL',
                       'SCOREBOARD AFTER ACTION REPORT PLACED 2ND REDEPLOY'):
            self.assertIsNone(h.observe_frame('MAP 8 MODE STATS CASUAL RESURGENCE', 1, b'a'))
            self.assertEqual(h.observe_frame('MAP 8 MODE STATS CASUAL RESURGENCE', 1.25, b'b').event, 'started')
            for i in range(3):
                self.assertIsNone(h.observe_frame('SCOREBOARD ELIMINATED DOWNED ALL LOBBY', 2+i, bytes([i])))
            self.assertIsNone(h.observe_frame(result, 10, b'c'))
            self.assertEqual(h.observe_frame(result, 10.25, b'd').event, 'ended')
            self.assertIsNone(h.observe_frame(result, 10.5, b'e'))
            self.assertFalse(h.in_match)

    def test_reject_ambiguous_files(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            root = Path(tmp)
            start = time.time()
            a, b = root / 'a.mp4', root / 'b.mp4'
            a.touch()
            b.touch()
            self.assertEqual(match_output([a, b], root, start), [])
            self.assertEqual(match_output([a], root, start), [a])

    def test_correct_zero_and_group(self):
        h = Timeline()
        h.high = 9
        h.seen.update([8, 9])
        h.feed(1, '', ['18TH KILL', '10TH KILL'], frame='a', review=True)
        request = h.request
        h.feed(1.25, '', ['18TH KILL', '1ØTH KILL'], frame='b')
        self.assertEqual(dict(h.resolve(request, 18, 2))['kill']['ordinal'], 10)
        h.feed(5, '', ['11TH KILL'], frame='c')
        h.feed(5.25, '', ['11TH KILL'], frame='d')
        self.assertEqual(dict(h.finish(6))['double_kill']['ordinals'], '10, 11')

    def test_preserve_manual_recording(self):
        obs = Mock()
        obs.get_aitum_status.return_value = dict(success=True, recording=True)
        self.assertIsNone(observer.start_owned_match_recording(obs, observer.default_config(), None))
        obs.start_aitum_recording.assert_not_called()
        obs.stop_aitum_recording.assert_not_called()

    def test_dashboard_first_card_and_verified_file(self):
        import dashboard as d
        import json
        with ExitStack() as stack:
            temp = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=Path(__file__).parent)))
            stack.enter_context(patch.object(d, 'RECENT_CLIPS_FILE', temp / 'recent.json'))
            stack.enter_context(patch.object(d.ObserverDashboard, '_show_password_dialog'))
            stack.enter_context(patch.object(d.ObserverDashboard, '_request_clip_thumbnail'))
            stack.enter_context(patch.object(d.tk.Tk, 'deiconify'))
            try:
                panel = d.ObserverDashboard()
            except d.tk.TclError as exc:
                if 'display' in str(exc):
                    self.skipTest('Tk unavailable')
                raise
            stack.callback(panel.root.destroy)
            def send(kind, **payload):
                panel._handle_line('[DASHBOARD_' + kind + '] ' + json.dumps(payload))
            for _ in range(22):
                send('EVENT', category='elimination', decision='save_clip')
            self.assertEqual(len(panel.feed_inner.pack_slaves()), 20)
            send('EVENT', category='elimination', decision='ignore')
            send('CLIP', category='double_kill', accepted=True, event_count=2)
            self.assertEqual(panel.detection_counts['kills'], 22)
            self.assertEqual(panel.detection_counts['double_kills'], 1)
            self.assertEqual(panel.backtrack_requests, 1)
            self.assertEqual(panel.clip_count, 0)
            path = temp / 'confirmed.mp4'
            path.touch()
            send('FILE', path=str(path))
            send('FILE', path=str(path))
            self.assertEqual(panel.clip_count, 1)
            self.assertEqual(panel.recent_clips, [str(path.resolve())])
            send("MATCH", status="match_started", boundary_ns=12, recording_mode="backtrack")
            self.assertEqual(panel.clip_count, 0)
            self.assertEqual(panel.backtrack_requests, 0)
            self.assertEqual(panel.detection_counts["kills"], 0)
            self.assertEqual(panel.detection_counts["double_kills"], 0)
            self.assertEqual(panel.event_total.cget("text"), "0")
            send("FILE", path=str(path), requested_ns=11)
            self.assertEqual(panel.clip_count, 0)
            self.assertEqual(panel.recent_clips, [str(path.resolve())])
            self.assertEqual(panel.clip_count_label.cget("text"), "0 VÍDEO(S)")
            send("EVENT", category="elimination", decision="save_clip")
            self.assertEqual(panel.stat_labels["kills"].cget("text"), "1")
            send("FILE", path=str(path), requested_ns=13)
            self.assertEqual(panel.clip_count, 1)
            self.assertFalse(any("Painel:" in row for row in panel.diagnostic_log))

    def test_limit_is_per_match(self):
        import auto_highlights as ah
        from types import SimpleNamespace
        groups = [dict(match=mid, sequence=str(i), first_seconds=i+10, last_seconds=i+10,
                       count=1, ordinals=str(i)) for i, mid in enumerate(['a', 'a', 'b', 'b'])]
        with ExitStack() as stack:
            root = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=Path(__file__).parent)))
            stack.enter_context(patch.object(ah, 'tools', return_value=('ffmpeg', 'ffprobe')))
            stack.enter_context(patch.object(ah, 'probe', return_value=dict(duration=50, audio=True)))
            stack.enter_context(patch('hud038.scan.analyse_video', return_value=(groups, [], 0)))
            render = stack.enter_context(patch.object(ah, 'make_individual_clips', return_value=[]))
            ah.analyse_recorded_match(SimpleNamespace(input_video=[Path(__file__)], output_dir=root,
                model='test', before=8, after=6, maximum_highlights=1))
            self.assertEqual([p.frame_id for p in render.call_args.args[1]], ['0', '2'])

    @patch.dict("os.environ", DMGHOST_BACKTRACK_ONLY="0")
    def test_full_mode_connected_session_needs_no_click(self):
        # Simulated OBS and OCR. Real control loop, no dashboard commands.
        with ExitStack() as stack:
            root = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=Path(__file__).parent)))
            stack.enter_context(redirect_stdout(io.StringIO()))
            cfg = observer.default_config()
            cfg['obs']['source_name'] = 'MIRABOX'
            def substitute(name, **kwargs):
                return stack.enter_context(patch.object(observer, name, **kwargs))
            substitute('load_config', return_value=cfg)
            substitute('create_event_directory', return_value=root)
            substitute('validate_obs_source', return_value=(1600, 900))
            substitute('test_ocr_image_processing')
            substitute('probe_ollama', side_effect=ConnectionError())
            substitute('read_aitum_backtrack_auto_start', return_value=(False, 'test'))
            substitute('discover_aitum_recording_directory', return_value=(root, 'test'))
            substitute('WindowsOCR').return_value.request.return_value = dict(
                available=True, available_languages=['en-US'])
            mock = substitute('ObsWebSocket').return_value
            mock.get_version.return_value = {}
            mock.get_inputs.return_value = []
            mock.get_aitum_version.return_value = '1.6.7'
            state = dict(success=True, recording=False)
            mock.get_aitum_status.side_effect = lambda *a: state.copy()
            path = root / 'match.mp4'
            def change(active):
                state['recording'] = active
                if active:
                    path.touch()
                return state.copy()
            mock.start_aitum_recording.side_effect = lambda *a: change(True)
            mock.stop_aitum_recording.side_effect = lambda *a: change(False)
            substitute('wait_for_new_recordings', return_value=[path])
            analyse = substitute('launch_match_analysis')
            samples = iter(enumerate(['CHOOSE LANDING ZONE']*2 + ['PLAY AGAIN']*2))
            def capture(*args):
                i, label = next(samples)
                if i == 3:
                    (root / '.dashboard-stop').touch()
                return bytes([i]), label, (1600, 900), {}
            substitute('capture_ocr', side_effect=capture)
            observer.run_observer(root / 'test.json', '', True)
            mock.start_aitum_recording.assert_called_once()
            mock.stop_aitum_recording.assert_called_once()
            mock.start_aitum_backtrack.assert_not_called()
            analyse.assert_called_once()
            self.assertEqual(analyse.call_args.args[0], [path])
