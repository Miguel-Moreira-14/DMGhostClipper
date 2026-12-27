"""Spatial evidence for condensed HUD notifications. No access to session order."""
from base64 import b64decode
from math import sqrt

# Five columns, nine rows. The raised feminine ordinal includes a separate underline.
GLYPHS = (
    (14,17,17,17,17,17,17,17,14),
    (4,12,20,4,4,4,4,4,4),
    (14,17,1,1,2,4,8,16,31),
    (14,17,1,1,6,1,1,17,14),
    (2,6,6,10,10,18,31,2,2),
    (31,16,16,30,17,1,1,17,14),
    (14,17,16,30,17,17,17,17,14),
    (31,1,1,2,2,4,4,8,8),
    (14,17,17,17,14,17,17,17,14),
    (14,17,17,17,17,15,1,17,14),
    (0,14,2,14,10,14,14,0,0),
)


def mask(rows):
    return [j*5+i for j,row in enumerate(rows) for i in range(5) if row & (16>>i)]


MASKS = [mask(rows) for rows in GLYPHS]


def rank(image, s, center, suffix=False):
    scores = [-1.] * len(MASKS)
    variants = [10] if suffix else range(10)
    for dx in range(-2,3):
        for dy in (-1,0,1):
            xs = [round(center + dx + i*.107*s) for i in range(-2,3)]
            if min(xs)<0:
                continue
            patch = [image[round(s+dy+j*.116*s)*9*s+x] for j in range(-4,5) for x in xs]
            mean = sum(patch)/45
            norm = sqrt(sum((x-mean)**2 for x in patch)+5000)
            for k in variants:
                ink = MASKS[k]
                value = sum(patch[i]-mean for i in ink)/(norm*sqrt(len(ink)*(1-len(ink)/45)))
                scores[k] = max(scores[k],value)
    return sorted(((round(score,3),n) for n,score in enumerate(scores)),reverse=True)[:2]


def inspect(loc):
    image = b64decode(loc['strip'])
    s = loc['scale']
    return [rank(image,s,s*x,i==2) for i,x in enumerate((1.21,2.02,2.84))]


def read_label(loc, views):
    """Report separate lettering, suffix and digit evidence. Never complete gaps."""
    tens, units, suffix = inspect(loc)
    def reliable(pair):
        (score,_),(runner,_) = pair
        return score >= .46 and score-runner >= .055

    # Background textures may correlate with a digit without a light stroke.
    # An obscured leading digit must not silently turn a two-digit label into one.
    raw=b64decode(loc['strip'])
    s=loc['scale']
    bright=sum(max(raw[j*s*9+int(.9*s):j*s*9+int(1.5*s)])>=160
               for j in range(s//2,s+s//2))/s
    scores = [p[0][0] for p in (tens,units,suffix)]
    result = dict(x=loc['x'], y=loc['y'], scale=loc['scale'], tracked=loc['tracked'],
                  cyan=loc['cyan'], shape=round(loc['score'],3), scores=scores,
                  variant='green-glyph', ordinal=None, reason='partial')
    if scores[2] < .40:
        result['reason']='suffix'
    elif not reliable(units) or (.22<bright<.6) or (bright>=.6 and not reliable(tens)):
        result['reason']='uncertain_digit'
    else:
        first = tens[0][1] if bright>=.6 else 0
        n = first*10 + units[0][1]
        if n and (first or bright<=.22):
            result.update(ordinal=n,reason='complete')
    # Report plausible alternatives only when the suffix is independently visible.
    # A thin fragment can resemble a 1 even when it is the edge of a wider digit.
    options=[]
    if scores[2]>=.40 and (bright<=.22 or (bright>=.6 and reliable(tens))):
        prefix=tens[0][1]*10 if bright>=.6 else 0
        options=[prefix+n for score,n in units if score>=.40 and scores[1]-score<=.10 and prefix+n]
    result['options']=options
    if units[0][1]==1 and scores[1]<.60 and result['ordinal']:
        result.update(ordinal=None,reason='uncertain_digit')
    from .hud import numbers
    observed=set().union(*(numbers(view,'pt') for view in views[:4]))
    if observed and result['ordinal'] and observed!={result['ordinal']}:
        result.update(ordinal=None,reason='ocr_conflict',options=[])
    return result


def spatial_ocr(data):
    """Use complete adjacent words from the existing full-frame pass at any position."""
    from .hud import numbers, LABELS
    words=data.get('full',[])
    labels=[]
    for i,word in enumerate(words):
        phrase=''
        left=word
        for other in words[i:i+3]:
            h=max(word['h'],other['h'])
            gap=(other['x']-left['x']-left['w'])*data['width']
            if other is not word and (abs(other['y']-word['y'])>.45*h or
                                      not -2<=gap<=h*data['height']*2):
                break
            phrase=(phrase+' '+other['t']).strip()
            left=other
            if len(phrase)>24:
                break
            if any(pattern.fullmatch(phrase) for pattern in LABELS.values()):
                values=numbers(phrase)
                if len(values)==1:
                    labels.append(dict(x=round(word['x']*data['width']),
                        y=round(word['y']*data['height']),scale=max(1,round(h*data['height'])),
                        tracked=False,shape=None,variant='full-ocr',ordinal=values.pop(),
                        reason='complete',ocr=[phrase]))
    return labels[0] if len(labels)==1 else None


def same_region(a,b):
    scale = max(a['scale'],b['scale'])
    return (abs(a['x']-b['x']) <= scale and abs(a['y']-b['y']) <= scale
            and min(a['scale'],b['scale']) >= .75*scale)

