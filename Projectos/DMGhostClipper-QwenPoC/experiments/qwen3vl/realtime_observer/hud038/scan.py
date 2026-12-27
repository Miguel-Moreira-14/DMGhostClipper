"""Passagem cronológica do HUD. Uma revisão visual em curso por vídeo."""
import asyncio
import base64
import hashlib
import re
from contextlib import aclosing

from .adaptive import read_label, spatial_ocr
from .horizontal import read_horizontal
from .hud import DEPLOY, END, SKIP, SPECTATOR, Timeline, numbers
from .media import frames, recognition, review_panel
from .ocr import OCR


async def analyse_video(path, model, total):
    timeline = Timeline()
    ocr = OCR()
    events = []
    excluded = []
    last_review = -100
    failures = 0

    async def sample(t, frame):
        nonlocal last_review, failures
        data, text, views = await ocr.read(frame)
        if not data['valid']:
            events.extend(timeline.expire(t, True))
            return
        blocked = re.search('|'.join((SKIP, END, SPECTATOR, DEPLOY)), ' '.join(text.upper().split()))
        if blocked:
            excluded.append(t)
        hits = [n for s in views for n in numbers(s, 'en')]
        horizontal = None
        if data.get('banner') and not blocked:
            horizontal = read_horizontal(base64.b64decode(data['banner']), base64.b64decode(data['counter']))
        loc = data.get('adaptive')
        panel = read_label(loc, views) if loc else None
        if not panel and not hits and not data.get('banner'):
            panel = spatial_ocr(data)
        options = set(hits)
        if horizontal:
            options.add(horizontal)
        ambiguous = len(options) > 1 or (hits and hits[0] > timeline.high + 3)
        uncertain = panel and (not panel.get('ordinal') or hits or
                               (not panel.get('tracked') and panel['ordinal'] > timeline.high + 3))
        ask = bool(model and not blocked and t - last_review >= 2 and (ambiguous or uncertain))
        events.extend(timeline.feed(t, text, views, horizontal=horizontal, panel=panel,
                                    frame=hashlib.sha256(frame).digest(), review=ask))
        if timeline.request:
            key = timeline.request
            last_review = t
            try:
                # The live capture is a separate process. Pause only the offline
                # reader so no frame is lost while the model examines the crop.
                if panel:
                    value = (await asyncio.to_thread(review_panel, model, data['crop']))['ordinal']
                else:
                    value = await asyncio.to_thread(recognition, model, data['crop'])
            except (OSError, ValueError, KeyError, TypeError, ConnectionError):
                failures += 1
                value = None
            events.extend(timeline.resolve(key, value, t))

    try:
        async with aclosing(frames(path, 4, 1600)) as stream:
            async for t, frame in stream:
                await sample(t, frame)
                if total - t > .25 and any(c.first == t and c.region == 'banner' and not c.complete
                                           for c in timeline.pending.values()):
                    async with aclosing(frames(path, 30, 1600, offset=t+.125, span=.125)) as extra:
                        async for at, image in extra:
                            await sample(at, image)
        events.extend(timeline.finish(total))
        return [e for _, e in events if 'ordinals' in e], excluded, failures
    finally:
        await ocr.close()
