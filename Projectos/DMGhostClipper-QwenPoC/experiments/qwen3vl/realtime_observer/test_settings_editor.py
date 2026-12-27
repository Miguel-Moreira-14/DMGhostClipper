import json
import tempfile
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from PIL import Image
import dashboard as d
from observer import default_config


class SettingsTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.folder = Path(stack.enter_context(tempfile.TemporaryDirectory(dir=Path.cwd())))
        for name, file in [('CONFIG','config.json'),('RECENT_CLIPS_FILE','recent.json'),
                           ('CLIP_THUMB_CACHE_DIR','thumbs')]:
            stack.enter_context(patch.object(d,name,self.folder/file))
        d.CLIP_THUMB_CACHE_DIR.mkdir()
        config = default_config()
        config['obs']['source_name']='MIRABOX'
        config['custom']={'keep':123}
        d.CONFIG.write_text(json.dumps(config),encoding='utf8')
        for method in ('_show_password_dialog','_request_clip_thumbnail'):
            stack.enter_context(patch.object(d.ObserverDashboard,method))
        self.app = d.ObserverDashboard()
        root = self.app.root
        stack.callback(root.destroy)
        self.addCleanup(lambda: [root.after_cancel(job) for job in root.tk.call('after','info')])
        root.attributes('-alpha',0)
        root.geometry('1180x800')
        root.deiconify()
        root.update()

    def test_edit(self):
        self.app._navigate_page('settings')
        form = self.app.settings_editor
        field = form.values['analysis.clip_quiet_seconds']
        saved = d.CONFIG.read_bytes()
        field.set('25')
        form.reload()
        self.assertEqual(float(field.get()),10)
        field.set('-1')
        form.save_button.invoke()
        self.assertEqual(d.CONFIG.read_bytes(),saved)
        field.set('7,5')
        form.save_button.invoke()
        config = json.loads(d.CONFIG.read_bytes())
        self.assertEqual(config['analysis']['clip_quiet_seconds'],7.5,form.notice.cget('text'))
        self.assertEqual(config['custom'],{'keep':123})
        config['analysis']['clip_quiet_seconds']=9
        d.CONFIG.write_text(json.dumps(config),encoding='utf8')
        field.set('6')
        form.save_button.invoke()
        self.assertEqual(json.loads(d.CONFIG.read_bytes()),config)
        self.assertIn('mudou',form.notice.cget('text'))

    def test_clip_layout(self):
        a = self.app
        paths=[]
        for i in range(12):
            path=self.folder/f'clip_{i}.mp4'
            path.touch()
            paths.append(str(path))
            Image.new('RGB',(100,180)).save(d.clip_thumbnail_cache_path(path))
        a._count_files(paths)
        a._add_recent_clips(paths)
        for size in ('1180x800','1680x1000'):
            a.root.geometry(size)
            a.root.update()
            a.dashboard_canvas.yview_moveto(1)
            a.root.update()
            card=a.clip_inner.pack_slaves()[0]
            poster,details=card.pack_slaves()
            self.assertEqual(poster.winfo_height(),74)
            self.assertGreaterEqual(details.winfo_height(),details.winfo_reqheight())
            self.assertGreaterEqual(a.clip_canvas.winfo_height(),card.winfo_height()+2)
            self.assertLessEqual(card.winfo_rooty()+card.winfo_height(),a.root.winfo_rooty()+a.root.winfo_height())
            self.assertTrue(all(i.width()<i.height()==74 for i in a.clip_thumbnail_images.values()))
            self.assertTrue(a.clip_thumbnail_images)
            a.clip_canvas.xview_scroll(1,'units')
            a.root.update()
            self.assertEqual(a.clip_canvas.canvasx(0)%a.clip_step,0)

