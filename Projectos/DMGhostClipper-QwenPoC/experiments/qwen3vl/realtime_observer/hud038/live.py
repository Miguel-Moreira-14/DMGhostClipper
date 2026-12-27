"""Live HUD fusion for the MIRABOX source. No frames persisted here."""
import base64
import re
from collections import deque
from .horizontal import _digit, read_horizontal
from .hud import MEDALS, numbers, SKIP, END, SPECTATOR, DEPLOY
from .media import recognition, infer


def review_counter(model, strip):
    """Read only the skull and its number. Do not prime the model with the OCR result."""
    from io import BytesIO
    from PIL import Image
    image = Image.frombytes("RGB", (100, 60), strip, "raw", "BGR")
    image = image.crop((34, 0, 66, 50)).resize((256, 400), Image.Resampling.BICUBIC)
    buf = BytesIO()
    image.save(buf, format="PNG")
    reply = infer(model, "Read the number directly below the skull icon. Output digits only. "
                  "If the skull or digits are unclear return NONE.", base64.b64encode(buf.getvalue()).decode())
    return int(reply) if re.fullmatch(r"[1-9]\d?", reply) else None


def upper_counter(strip):
    """Match the white or blue digits below the skull at native 1920x1080."""
    if len(strip) != 18000:
        return None
    def light(x, y):
        p = (y*100+x)*3
        b,g,r = strip[p:p+3]
        return max(0, min(b, g+30, r+105) - 105)
    if sum(light(x,y)>68 for y in range(6,12) for x in range(46,54)) < 30:
        return None
    best = {}
    for y in (30,31,32):
        rows = [[light(x,j) for x in range(36,64)] for j in range(y,y+14)]
        for centers in [(14,), (10,18), (11,17), (10,17), (11,18)]:
            parts = [_digit(rows,x) for x in centers]
            digits = [p[0][1] for p in parts]
            if len(digits)==2 and not 1<=digits[0]<=6:
                continue
            n = int("".join(map(str,digits)))
            score = sum(p[0][0] for p in parts)/len(parts)
            if min(p[0][0] for p in parts)<40:
                continue
            best[n]=max(best.get(n,0),score)
    ranked=sorted(best,key=best.get,reverse=True)
    if ranked and best[ranked[0]]>=49 and (len(ranked)==1 or best[ranked[0]]-best[ranked[1]]>=2):
        return ranked[0]
    return None


def red_label(strip):
    if len(strip) != 7200:
        return False
    # Red background and bright strokes across both halves of the notification.
    for left in (8, 52):
        red = white = 0
        for y in range(4, 20):
            for x in range(left, left+40, 2):
                k = (y*100+x)*3
                b,g,r = strip[k:k+3]
                red += r > 90 and r > max(g,b)+23
                white += min(r,g,b) > 155
        if red < 85 or white < 9:
            return False
    return True


class LiveHUD:
    """Fuse the observed ordinal, skull counter and bounded, asynchronous review."""
    def __init__(self, executor, model):
        self.executor = executor
        self.model = model
        self.job = None
        self.reset()

    def reset(self):
        self.samples = deque(maxlen=48)
        self.high = 0
        self.medals = deque(maxlen=32)
        self.rises = deque(maxlen=10)
        self.awaiting_medal = None
        self.continuous_high = False
        self.batch = []
        self.reviews = deque(maxlen=5)
        self.personal = deque(maxlen=12)
        self.away = False
        self.return_sample = None
        self.return_at = None
        self.before_death = None
        self.last_counter = None
        self.change = None
        self.excluded_until = -1
        self.gulag_at = self.prepared_at = -100
        self.counter_review = False
        self.baseline = None
        self.ticket = None
        self.last_ask = -100
        self.held = False

    def _last_personal_rise(self, now):
        """Freeze only corroborated evidence from before the death overlay."""
        n = self.high + 1
        frames = [row for row in self.personal if 0 < now-row[0] <= 2.5]
        if len(frames) < 4 or now-frames[-1][0] > .75:
            return None
        # The previous own total, then three distinct frames with the new
        # number in the exact skull cell. Never read digits from the killcam.
        recent = frames[-3:]
        if not any(self.high in row[2:] for row in frames[:-3]):
            return None
        if not all(word == n and glyph in (None,n) for _,_,word,glyph in recent):
            return None
        if sum(glyph == n for _,_,_,glyph in recent) < 2:
            return None
        self.high = n
        self.last_counter = (n,recent[-1][0])
        return n,recent[0][0],"counter_before_death"

    def _confirmed_medal(self, at, size):
        # The same notification can appear twice in a single OCR result.
        return len({key for stamp,key,n in self.medals
                    if n == size and at-1 <= stamp <= at+7}) >= 2

    def _rise(self, number, at):
        return next((old for stamp,old,new in reversed(self.rises)
                     if new == number and abs(stamp-at) <= 2), None)

    def pending_before(self, deadline):
        if self.awaiting_medal and self.awaiting_medal[1] <= deadline:
            return True
        # Wait only for evidence captured inside the current sequence window.
        if any(at <= deadline for at, *_ in self.reviews):
            return True
        return any(item and item[0] <= deadline for item in
                   (self.ticket, (self.change[1],) if self.change else None))

    def feed(self, t, key, data, text, views):
        text = ' '.join(text.upper().split())
        self.batch = []
        if re.search(r"CHOOSE (?:A )?LANDING ZONE|ZONA DE ATERRISSAGEM", text):
            # A warm-up death cannot carry into the first deployment.
            self.reset()
            return None
        watching = re.search(SPECTATOR + r"|SPECTATING|REQUEST REDEPLOYMENT|PREVIOUS PLAYER|NEXT PLAYER|KILL[- ]?CAM|KILLED BY", text)
        final = None
        if watching:
            if not self.away and watching.group() in ("KILLED BY","KILLCAM","KILL CAM","KILL-CAM"):
                final = self._last_personal_rise(t)
            if not self.away:
                self.before_death = self.last_counter
                self.last_counter = None
                self.gulag_at = self.prepared_at = -100
            self.away = True
            self.return_at = self.return_sample = None
        elif re.search(r"\bGULAG\b", text):
            self.gulag_at = t
        excluded = re.search('|'.join((SKIP, END, SPECTATOR, DEPLOY, r"AAR SUMMARY")), text)
        if self.away and not watching and not excluded:
            if re.search(r"PREPARE\s*TO\s*FIGHT", text) and t-self.gulag_at < 45:
                self.prepared_at = t
            # Require two different frames of first-person return evidence. A
            # teammate redeploy or a parachute prompt alone is insufficient.
            personal = re.search(r"BROUGHT YOU BACK|YOU[' ]?RE BACK|YOU HAVE BEEN REDEPLOYED|TROUXE VOC[EÊ] DE VOLTA", text)
            respawn = re.search(r"REDEPLOYING|DEPLOY PARACHUTE|REMOBILIZA", text)
            released = t-self.gulag_at < 45 and re.search(r"RELEASED|GULAG VICTORY", text)
            duel = ("GULAG MATCH" in text and 1.5 < t-self.prepared_at < 30
                    and not re.search(r"NEXT|PREPARE|WAITING|WATCHING", text))
            if (personal and respawn) or released or duel:
                kind = 'duel' if duel else 'return'
                prev = self.return_sample
                if prev and prev[2] == kind and 0 < t-prev[0] <= 2 and prev[1] != key:
                    self.away = False
                    self.return_at = t
                    self.return_sample = None
                    self.excluded_until = t
                elif not prev or prev[2] != kind or t-prev[0] > 2:
                    self.return_sample = (t,key,kind)
        if excluded or watching:
            self.excluded_until = t + 1.5
        if self.away or t < self.excluded_until:
            self.samples.clear()
            self.ticket = self.change = None
            self.held = False
            self.baseline = None
            self.personal.clear()
            self.reviews.clear()
            self.medals.clear()
            self.continuous_high = False
            self.rises.clear()
            self.awaiting_medal = None
            return final
        for name,size in (("double_banner",2),("triple_banner",3)):
            if re.search(MEDALS[name].replace("[- ]?", "[- ]*") + r"\b", text):
                self.medals.append((t,key,size))
        strip = base64.b64decode(data.get('skull') or '')
        top = upper_counter(strip)
        if not any(row[1] == key for row in self.personal):
            digits = [int(w["t"]) for w in data.get("full", ())
                      if 1850 <= w["x"]*1920 < 1875 and 62 <= w["y"]*1080 < 90
                      and re.fullmatch(r"[0-9]{1,2}", w["t"])]
            word = digits[0] if len(digits)==1 else None
            self.personal.append((t,key,word,top))
            # Windows OCR often sees only the tens digit. Require a repeated
            # full number at the skull before using it as a fallback.
            if word is not None and word >= 10 and sum(
                    row[2] == word and t-row[0] <= 1 for row in self.personal) >= 2:
                if top is None or top < 10 or top not in (self.high,self.high+1):
                    top = word
        if not data.get("valid") and not data.get("toast"):
            return self.resolve(t, key, set(), top, False, "", strip)
        banner = base64.b64decode(data.get('banner') or '')
        glyph = read_horizontal(banner, base64.b64decode(data.get('counter') or ''))
        red = red_label(base64.b64decode(data.get('toast') or ''))
        labels = set().union(*(numbers(v) for v in views))
        if glyph:
            labels.add(glyph)
        labels = {n for n in labels if self.high < n < 100}
        return self.resolve(t, key, labels, top, red, data['crop'], strip)

    def resolve(self, t, key, labels, top, red, crop, strip=None):
        if any(s[1] == key for s in self.samples):
            return None
        self.samples.append((t,key,labels,top,red))
        recent = [s for s in self.samples if t-s[0] <= 1.65]
        votes = {}
        for row in recent:
            for n in row[2]:
                if n > self.high:
                    votes.setdefault(n, []).append(row[0])
        repeated = [s[0] for s in recent if s[3] == top]
        stable = top is not None and len(repeated)>=2
        if stable and top == self.high:
            self.baseline = top
        # Remember the last sustained on-screen value independently of saved clips.
        # A first sighting, a jump, or a switch to another player is not a kill.
        if stable and len(repeated) >= 3 and recent[-2][3] == top:
            if self.return_at is not None:
                # The first stable value consumes the return. Never invent
                # missing ordinals or treat a spectated count as our baseline.
                old = self.before_death
                if (old and old[0] == self.high and top == self.high+1
                        and t-old[1] <= 60 and t-self.return_at <= 6):
                    self.change = (top, repeated[0])
                self.return_at = self.before_death = None
            elif self.last_counter and self.last_counter[0] != top:
                old, last = self.last_counter
                continuous = last >= self.excluded_until and t-last <= 4
                if continuous and top > self.high and 1 <= top-old <= 3:
                    self.rises.append((repeated[0],old,top))
                if top == old+1 and top > self.high and continuous:
                    self.change = (top, repeated[0])
                else:
                    self.change = None
            self.last_counter = (top, t)
        if self.change and t-self.change[1] > 12:
            self.change = None
        red_times = [s[0] for s in recent if s[4]]
        expected = self.high+1
        # Keep a short ordered buffer of distinct announcements. A changing
        # counter must not overwrite the crop currently being reviewed.
        while self.reviews and (t-self.reviews[0][0]>10 or self.reviews[0][1]<=self.high):
            self.reviews.popleft()
        # A sustained rise can outlive the lower toast. Reconcile from the
        # previous stable value, even if an earlier ordinal went unconfirmed.
        rise = next((stamp for stamp,old,new in reversed(self.rises)
                     if top == new and t-stamp <= 8), None)
        reconcile = (rise is not None and len(repeated)>=3 and strip and len(strip)==18000)
        if (self.model and top is not None and top>expected and (red or top in labels or reconcile)
                and not (self.awaiting_medal and self.awaiting_medal[0]==top)
                and not (self.ticket and self.ticket[2]==top)):
            if not any(row[1]==top for row in self.reviews):
                self.reviews.append((rise if reconcile else t,top,crop,strip))
        self.held = bool(votes or self.change or self.ticket or self.reviews or (red_times and top == expected))
        answer = None
        self.batch = []
        if self.job and self.job.done():
            try:
                result = self.job.result()
            except Exception:
                result = None
            self.job = None
            if self.ticket and t-self.last_ask <= 10 and t-self.ticket[0] <= 12:
                at, options, counter = self.ticket
                if result and result > self.high and (result in options or result == counter):
                    if self.counter_review:
                        if self.change == (result, at) and stable and top == result and len(repeated)>=3:
                            answer = (result, at, 'counter_qwen')
                    elif result == expected:
                        if not stable or top in (result,self.high) or result in options:
                            answer = (result, at, 'hud_qwen')
                    elif counter == result and result in options:
                        # Both the stable skull and Qwen must agree on jumps.
                        answer = (result, at, 'jump_qwen')
            self.ticket = None
        if self.ticket and t-self.last_ask > 10:
            self.ticket = None
        # A short label between two longer ones still needs its own evidence.
        brief = next((s for s in recent if expected in s[2] and s[3]==expected and s[4]), None)
        if brief and top == expected+1 and top in labels and red:
            answer = (expected,brief[0],"rapid_hud")
        elif stable and top == expected and top in votes:
            answer = (top, votes[top][0], 'hud_counter')
        elif stable and top == expected and self.baseline == self.high and len(red_times)>=2 and len(repeated)>=3:
            answer = (top, max(red_times[0], repeated[0]), 'counter_banner')
        elif expected in votes and len(votes[expected])>=2 and not (stable and top>expected):
            answer = (expected, votes[expected][0], 'hud_repeated')
        if answer and answer[2] == "jump_qwen":
            n, at, source = answer
            old = self._rise(n, at)
            # A brief OCR gap can hide the earlier stable sample. Use the
            # confirmed ordinal only within the same uninterrupted player view.
            if old is None and self.continuous_high and n-self.high in (2,3):
                old = self.high
            if old is not None and n-old in (2,3) and old >= self.high:
                self.awaiting_medal = (n,at,source,old)
                answer = None
        if self.awaiting_medal:
            total,stamp,kind,old = self.awaiting_medal
            size = total-old
            if self.high >= total:
                self.awaiting_medal = None
            elif self._confirmed_medal(stamp,size):
                source = "triple_qwen" if size==3 else "double_qwen"
                # One observed grouped increase. Share its timestamp instead
                # of manufacturing individual kill times.
                self.batch = [(num,stamp,source) for num in range(max(old,self.high)+1,total)]
                answer = (total,stamp,source)
                self.awaiting_medal = None
                self.medals.clear()
            elif t-stamp >= 7:
                answer = (total,stamp,kind)
                self.awaiting_medal = None
            else:
                self.held = True
                return None
        if answer:
            n, at, source = answer
            self.high = n
            self.continuous_high = True
            self.change = None
            self.baseline = n if stable and top==n else None
            # Preserve the next kill when confirmation arrives a few frames late.
            self.samples = deque((row for row in self.samples
                                  if row[0]>at and (any(v>n for v in row[2]) or (row[3] or 0)>n)),
                                 maxlen=48)
            self.held = False
            self.ticket = None
            return n, at, source
        if not self.model or self.job:
            return None
        self.counter_review = False
        for at, number, image, skull in list(self.reviews):
            if number <= self.high:
                continue
            supporting = [s for s in self.samples if s[3]==number and abs(s[0]-at)<1.65]
            if number-self.high > 3 and self._rise(number,at) is None and not any(row[2] == number and abs(row[0]-at)<1.65 for row in self.personal):
                continue
            if len(supporting)<(3 if self.last_counter else 2):
                continue
            self.reviews.remove((at,number,image,skull))
            self.last_ask = t
            self.ticket = (at, {number}, number)
            # If the banner OCR disagrees, independently read the skull.
            if skull and len(skull)==18000 and (self._rise(number,at) is not None
                                                 or not any(number in s[2] for s in supporting)):
                self.job = self.executor.submit(review_counter,self.model,skull)
            else:
                self.job = self.executor.submit(recognition,self.model,image)
            return None
        if t-self.last_ask < 1.5:
            return None
        if (self.change and self.change[0] == top == expected and len(repeated) >= 4
                and strip and len(strip) == 18000 and t-self.change[1] < 9):
            self.counter_review = True
            self.last_ask = t
            self.ticket = (self.change[1], set(), top)
            self.job = self.executor.submit(review_counter, self.model, strip)
        elif expected in labels or (red and top == expected):
            self.last_ask = t
            self.ticket = (t, {expected}, None)
            self.job = self.executor.submit(recognition, self.model, crop)
        return None
