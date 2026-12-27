"""Visual cross-check for the 16:9 HUD. No session data or assumed kill order."""
from math import sqrt

# Strokes of the condensed counter font. Each row describes one scan line.
_DIGITS = (
    "7e 66 c3 c3 c3 c3 c3 c3 c3 c3 c3 c3 7e 3c",
    "18 38 f8 18 18 18 18 18 18 18 18 18 18 18",
    "7e 66 c3 c3 03 06 0c 18 30 60 c0 c0 ff ff",
    "7e 66 c3 c3 03 06 1c 06 03 03 c3 c3 7e 3c",
    "0c 0c 1c 1c 34 34 64 64 c4 ff ff 04 04 04",
    "ff ff c0 c0 de e6 c3 03 03 03 c3 c3 7e 3c",
    "3e 66 c3 c0 c0 dc e6 c3 c3 c3 c3 c3 7e 3c",
    "ff ff 03 03 06 06 0c 0c 18 18 30 30 30 30",
    "7e 66 c3 c3 c3 66 3c 66 c3 c3 c3 c3 7e 3c",
    "7e 66 c3 c3 c3 c3 c3 7b 03 03 c3 c3 7e 3c",
)
_MASKS = [tuple(i for i in range(112) if row[i//8] & (128 >> (i%8)))
          for row in map(bytes.fromhex,_DIGITS)]


def _digit(rows,center):
    scores=[-1.0]*10
    for offset in range(center-5,center-2):
        pixels=[v for row in rows for v in row[offset:offset+8]]
        avg=sum(pixels)/112
        norm=sqrt(sum((v-avg)**2 for v in pixels))
        if norm<90:
            continue
        for digit,mask in enumerate(_MASKS):
            n=len(mask)
            dot=sum(pixels[i] for i in mask)-n*avg
            score=dot/(norm*sqrt(n*(1-n/112)))
            scores[digit]=max(scores[digit],score)
    return sorted(((round(score*100,2),i) for i,score in enumerate(scores)),reverse=True)


def _counter(top,double):
    def cyan(p):
        b,g,r=top[p:p+3]
        return max(0,min(b-r-32,g-r+4,g-90,b-140,260-g))
    rows=[[cyan((y*100+x)*3) for x in range(100)] for y in range(42,56)]
    if not double:
        return [_digit(rows,50)]
    units=_digit(rows,53)
    # The very narrow 1 changes the centring of both glyphs.
    if units[0][1]==1:
        return [_digit(rows,48),_digit(rows,54)]
    return [_digit(rows,46),units]

def _banner(label):
    # Lower strokes remain visible underneath captions. Test the K, I and both Ls.
    def contrast(x):
        return sum(label[(y*100+x)*3+1] for y in range(12,17))/5
    line=list(map(contrast,range(100)))
    candidates=[]
    for double,base in [(False,52),(True,56)]:
        for shift in (-1,0,1):
            x=base+shift
            vals=[max(line[p:p+2])-(line[p-2]+line[p+3])/2 for p in (x,x+10,x+18,x+26)]
            candidates.append((sum(sorted(vals)[1:])/3,double,shift))
    return max(candidates)


def read_horizontal(label,top):
    """Require a cyan counter, ordinal suffix and KILL strokes in the same frame."""
    if len(label)!=6000 or len(top)!=18000:
        return None
    contrast,double,shift=_banner(label)
    if contrast<64:
        return None
    digits=_counter(top,double)
    if any(best[0]<50 or best[0]-runner[0]<4 for best,runner,*_ in digits):
        return None
    if not digits[0][0][1]:
        return None
    n=int(''.join(str(d[0][1]) for d in digits))
    ending=0 if 11<=n<=13 else n%10
    # Compare the exposed lower glyph strokes on both sides of the gap.
    strokes={1:(29,36),2:(25,29,34,38),3:(25,29,34,38)}.get(ending,(27,34,38))
    def strength(x):
        return sum(label[(y*100+x)*3+1] for y in range(12,17))/5
    def present(x):
        x+=shift+(4 if double else 0)
        return max(strength(x-1),strength(x),strength(x+1)) - min(strength(x-2),strength(x+2))>36
    if not all(present(x) for x in strokes):
        return None
    return n

# Only volatile fingerprints of accepted events. A left-aligned 1080-wide
# Aitum canvas can lose the top-right counter, but retains the original label.
_THUMB = 'crop=1080:1080:0:0,scale=32:32:flags=area'
