import asyncio
import base64
import json
import subprocess
from pathlib import Path


class OCR:
    proc = None
    on_fragment = None

    def __init__(self):
        self.lock = asyncio.Lock()

    async def read(self,frame):
        async with self.lock:
            try:
                return await self._read(frame)
            except BaseException:
                await self.close()
                raise

    async def _read(self,frame):
        if not self.proc:
            self.proc = await asyncio.create_subprocess_exec(
                'powershell.exe','-NoProfile','-NonInteractive','-ExecutionPolicy','RemoteSigned',
                '-File',str(Path(__file__).with_name('hud.ps1')),stdin=-1,stdout=-1,
                stderr=subprocess.DEVNULL,limit=8000000,creationflags=subprocess.CREATE_NO_WINDOW)
        self.proc.stdin.write(base64.b64encode(frame)+b'\n')
        await self.proc.stdin.drain()
        line=await asyncio.wait_for(self.proc.stdout.readline(),6)
        if line.strip()==b'FRAGMENT':
            if self.on_fragment:
                self.on_fragment()
            line=await asyncio.wait_for(self.proc.stdout.readline(),6)
        data = json.loads(line)
        if data.get('error'):
            raise RuntimeError('Windows OCR indisponível')
        def join(words):
            return ' '.join(x['t'] for x in words)
        views = [join([w for w in data['words'] if w['variant']==i]) for i in [0,1]]
        views.append(join(data['extra']))
        views.append(join(data['white']))
        views.append(join([w for w in data['full'] if .28<w['x']<.7 and .67<w['y']<.96]))
        views.append(join(data.get('tight',[])))
        views.append(join(data.get('contrast',[])))
        return data,join(data['full']),views

    async def close(self):
        if self.proc:
            self.proc.stdin.close()
            try:
                await asyncio.wait_for(self.proc.wait(),1)
            except TimeoutError:
                self.proc.kill()
                await self.proc.wait()
            self.proc = None
