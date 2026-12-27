"""Exercise an actual Tk editor and a short synthetic export without OBS or a camera."""
import json
import shutil
import subprocess
import tempfile
from pathlib import Path
import dashboard
import observer
from clip_render import Cut, Project, Job, probe


def verify():
    here = Path(__file__).resolve().parent
    for name in ("ffmpeg.exe", "ffprobe.exe"):
        assert Path(shutil.which(name)).resolve() == here.parents[3] / "bin" / name
    config = dashboard.CONFIG
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        dashboard.CONFIG = base / "config.json"
        dashboard.RECENT_CLIPS_FILE = base / "recent-clips.json"
        dashboard.CONFIG.write_text(json.dumps(observer.default_config()), encoding="utf8")
        app = dashboard.ObserverDashboard()
        try:
            app.dialog.withdraw()
            app._open_editor()
            app.editor.attributes("-alpha",0)
            app.root.update()
            assert app.editor.winfo_exists()
            assert app._read_obs_connection()[0] == "ws://127.0.0.1:4455"
            source = base / "source.mp4"
            subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","testsrc2=size=320x180:rate=30",
                            "-t","1","-c:v","libx264",str(source)],check=True,timeout=30)
            project = Project([Cut(str(source),1)])
            saved = base / "test.dmgclip"
            saved.write_text(project.dumps(), encoding="utf8")
            app.editor.open_project(str(saved))
            app.root.update()
            assert app.editor.cut.path == str(source)
            target = base / "output.mp4"
            Job().render(Project.load(saved),target)
            assert abs(probe(target)[2]-1)<.1
        finally:
            app.close()
    if not config.exists():
        config.parent.mkdir(parents=True,exist_ok=True)
        with config.open("x",encoding="utf8") as f:
            json.dump(observer.default_config(),f,indent=2)
    print("OK - painel, editor, projeto, FFmpeg e exportacao MP4")


if __name__=="__main__":
    verify()
