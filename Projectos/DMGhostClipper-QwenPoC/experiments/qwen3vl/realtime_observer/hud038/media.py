"""Leitura local a 4 FPS e revisão de recortes do HUD por Ollama."""
import asyncio
import http.client
import json
import subprocess
from .hud import numbers

async def frames(path,fps,width,*,offset=0,span=None):
    seek=['-ss',str(offset)] if offset else []
    limit=['-t',str(span)] if span else []
    proc = await asyncio.create_subprocess_exec('ffmpeg','-nostdin','-v','error','-threads','2',
        '-format_whitelist','mov,matroska,webm','-protocol_whitelist','file',*seek,'-i',str(path),*limit,'-an','-vf',f'fps={fps}:round=up,scale=min(iw\\,{width}):-2',
        '-threads','2','-q:v','2','-f','mjpeg','pipe:1',stdout=-1,stderr=-3,limit=12000000,
        creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        idx = 0
        while True:
            try:
                frame = await proc.stdout.readuntil(b'\xff\xd9')
            except asyncio.IncompleteReadError:
                break
            yield offset+idx/fps,frame
            idx += 1
        if await proc.wait() or not idx:
            raise ValueError('Erro de leitura')
    finally:
        if proc.returncode is None:
            proc.kill()
            while await proc.stdout.read(65536):
                pass
            await proc.wait()

def infer(model,prompt,crop):
    data = dict(model=model,prompt=prompt,stream=False,think=False,keep_alive='8s',
                options=dict(temperature=0,num_ctx=2048,num_predict=25))
    if prompt.startswith('HUD-JSON '):
        data['format']={'type':'object','required':['kind','label'],
                        'properties':{'kind':{'type':'string','enum':['kill','down','unknown']},
                                      'label':{'type':'string'}},'additionalProperties':False}
    if crop:
        data['images'] = [crop]
    client = http.client.HTTPConnection('127.0.0.1',11434,timeout=40)
    try:
        client.request('POST','/api/generate',json.dumps(data),{'Content-Type':'application/json'})
        response = client.getresponse()
        if response.status!=200:
            raise ConnectionError()
        return json.loads(response.read(65536))['response'].strip()
    finally:
        client.close()

def review_panel(model,crop):
    from .hud import LABELS
    prompt=('HUD-JSON Two views of one notification. Read only visible text. '
            'kind kill requires a complete ordinal including its suffix and BAIXA or KILL. '
            'Copy the exact label including ª or English suffix. For a knockdown use down. '
            'If any part is obscured use unknown and an empty label. Never guess.')
    answer=json.loads(infer(model,prompt,crop))
    if (not isinstance(answer,dict) or set(answer)!={'kind','label'} or
            answer['kind'] not in ('kill','down','unknown') or not isinstance(answer['label'],str)):
        raise ValueError('Invalid HUD reply')
    label=answer['label'].strip()
    if answer['kind']=='kill' and any(p.fullmatch(label) for p in LABELS.values()):
        values=numbers(label)
        if len(values)==1:
            return dict(kind='kill',label=label,ordinal=values.pop())
    return dict(kind='down' if answer['kind']=='down' else 'unknown',ordinal=None)


def recognition(model,crop):
    reply = infer(model,'Read only the fully visible ordinal and KILL. Two views of the same HUD. '
                  'If obscured or ambiguous output NONE. Never guess. Output the exact label or NONE.',crop)
    from .hud import ORDINAL
    values = numbers(reply) if ORDINAL.fullmatch(reply.strip()) else set()
    return next(iter(values)) if len(values)==1 else None
