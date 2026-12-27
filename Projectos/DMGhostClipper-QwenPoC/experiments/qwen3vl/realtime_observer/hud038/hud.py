"""Warzone HUD. All times are elapsed seconds in one source timeline."""
import re
from dataclasses import dataclass, field
import time
from .adaptive import same_region
from uuid import uuid4

ORDINAL = re.compile(r'\b([1-9]\d{0,2})\s*(ST|ND|RD|TH)\s*[:.,-]?\s*K[I1L]LL\b', re.I)
PORTUGUESE = re.compile(r'\b([1-9]\d{0,2})\s*\.?\s*ª\s*BAIXA\b', re.I)
LABELS = {'en': ORDINAL, 'pt': PORTUGUESE}
SPECTATOR = r'ASSISTIN[DO]O|SOLICITAR REMOBIL'
DEPLOY = r'\bDEPLOYMENT WILL BEGIN|CHOOSE (?:A )?LANDING ZONE|WAITING\W+LOADING LEVEL|\bMOBILIZA\S{1,4} COM[EÉ]\S{1,2}A EM|ONA DE ATERRISSAGEM'
MEDALS = {
    'downed': r'ENEMY DOWNED|INIMIGO DERRUBADO',
    'headshot': r'HEAD ?SHOT|TIRO NA CABEÇA',
    'elimination_notice': r'ELIMINATED|ELIMINATION|ELIMINADO',
    'squad_wipe': r'(?:SQUAD|TEAM) WIPED?',
    **{n+'_banner':n.upper()+r'[- ]?KILL' for n in ('double','triple','quad','fury','multi')},
}
# Dialogue can mention the map during active play. Keep standalone menu labels.
SKIP = r'SPECTATING|REQUEST REDEPLOYMENT|SCOREBOARD|(?<!YOUR )TAC[- ]?MAP|PLACAR|MAPA TÁTICO|LOADOUTS|EDIT LOADOUT|LEADERBOARD|MATCHMAKING|SEARCHING FOR A MATCH'
START = r'DEPLOYMENT WILL BEGIN|WARM[- ]?UP|CHOOSE YOUR LOADOUT|PREPARE TO DEPLOY|MATCH STARTING|PRE[- ]?GAME|DEPLOYING|SQUAD DEPLOYED|CIRCLE CLOSING|GAS IS MOVING|SAFE ZONE|LOADOUT DROP'
END = r'PLAY AGAIN|LEAVE MATCH|MATCH SUMMARY|FIND A MATCH|YOUR SQUAD PLACED|JOGAR NOVAMENTE|WARZONE VICTORY|VITÓRIA'
def numbers(text, language=None):
    found = set()
    for lang,pattern in LABELS.items():
        if lang!='en' and language in (None,lang):
            found.update(int(m[1]) for m in pattern.finditer(text))
    if language not in (None,'en'):
        return found
    # A slashed HUD zero can be transcribed as Ø. Keep the full label
    # and suffix checks, and only normalise inside a multi-digit number.
    for digits, suffix in ORDINAL.findall(re.sub(r'(?<=\d)Ø','0',text.upper())):
        n = int(digits)
        expected = 'TH' if 11 <= n%100 <= 13 else {1:'ST',2:'ND',3:'RD'}.get(n%10,'TH')
        if suffix == expected:
            found.add(n)
    return found



WINDOW = 1.5

# These are loading/deployment cues, not kills. Only a full-recording
# session opts into pre-roll. Plain lobby/map names are not sufficient.
EARLY = (r'DE.{2,7}MENT WILL BEGIN|CHOOSE (?:A )?LANDING ZONE|'
         r'MOBILIZA\S{1,4} COM[EÉ]\S{1,2}A EM|ZONA DE ATERRISSAGEM|'
         r'MAP\s*.?\s*MODE\s+STATS.*(?:RESURGENCE|BATTLE ROYALE)|'
         r'GAME PROGRESSION IS LIMITED IN THIS MODE')


@dataclass
class Candidate:
    first: float
    region: str
    panel: dict | None
    id: str = field(default_factory=lambda: uuid4().hex)
    started: float = field(default_factory=time.monotonic)
    state: str = 'CANDIDATE'
    samples: dict = field(default_factory=dict)
    labels: dict = field(default_factory=dict)
    complete: set = field(default_factory=set)
    awaiting: bool = False
    requested: set = field(default_factory=set)
    request_frame: object = None
    adjacent: dict = field(default_factory=dict)
    visual: int | None = None
    conflict: bool = False
    glyph: bool = False
    evidence: dict = field(default_factory=dict)

    @property
    def options(self):
        return set().union(*(row[1] for row in self.samples.values()))

    def details(self,t):
        return dict(candidate_id=self.id,state=self.state,seconds=self.first,
                    resolved_at=t,region=self.region,options=sorted(self.options),
                    samples=len(self.samples),conflict=self.conflict,
                    decision_ms=round((time.monotonic()-self.started)*1000,2))


class Timeline:
    def __init__(self):
        self.match = ''
        self.high = self.count = self.total = 0
        self.group = []
        self.last = {}
        self.state = 'À espera'
        self.pending = {}
        self.seen = set()
        self.frames = set()
        self.boundary = 0
        self.ended = False
        self.transition = None
        self.last_marker = -100
        self.marker_frame = None
        self.last_confirmed = None
        self.request = None
        self.early = False
        self.prestart = None

    def close(self):
        if not self.group:
            return []
        rows, self.group = self.group, []
        k = len(rows)
        kind = {1:'single_kill',2:'double_kill',3:'triple_kill',4:'quad_kill'}.get(k,'multi_kill')
        return [(kind,dict(match=self.match,sequence=rows[0][2],first_seconds=rows[0][0],
                           last_seconds=rows[-1][0],count=k,ordinals=', '.join(str(r[1]) for r in rows)))]

    def discard(self,c,t,reason,rejected=False):
        self.pending.pop(c.id)
        c.state='REJECTED' if rejected else 'INCONCLUSIVE'
        return [('review',dict(c.details(t),match=self.match,reason=reason))]

    def expire(self,t,force=False):
        out=[]
        for c in list(self.pending.values()):
            if force or (not c.awaiting and t-c.first>WINDOW):
                out += self.discard(c,t,'boundary' if force else 'insufficient')
        return out

    def finish(self,t):
        out = self.expire(t,True)+self.close()
        if self.match:
            out.append(('match_end',dict(match=self.match,seconds=t)))
        self.match = ''
        self.high = self.count = 0
        self.seen.clear()
        self.frames.clear()
        self.last_confirmed=None
        self.ended = True
        self.state = 'Terminada'
        return out

    def slashed_zero(self,c):
        expected=self.high+1
        if (not c.conflict or c.region!='banner' or c.glyph or expected%10
                or self.high-1 not in self.seen or expected in self.seen
                or expected+8 not in c.options):
            return None
        if sum(expected in labels for labels in c.labels.values())>=2:
            return expected

    def decide(self,c,t):
        if c.awaiting:
            return []
        choice=c.visual
        if choice is not None and choice not in c.options:
            return self.discard(c,t,'unsupported_visual',True)
        corrected=self.slashed_zero(c)
        if corrected and (not choice or choice>self.high+3):
            c.evidence['repeated_zero_label']=True
            choice=corrected
        if c.conflict and not choice:
            return []
        if not choice and len(c.options)!=1:
            return []
        n=choice or next(iter(c.options))
        if n not in c.complete or (n>=100 and n>self.high+3 and not choice):
            return []
        support=[k for k,(_,opts) in c.samples.items() if n in opts]
        if choice and c.evidence.get('leading_digit_recovered'):
            support.append(c.request_frame)
        if len(support)<2 and not (c.glyph and not c.conflict):
            return []
        if c.conflict and self.seen.intersection(c.options) and not any(
                opts=={n} for _,opts in c.samples.values()):
            return []
        if n in self.seen or self.frames.intersection(support):
            return self.discard(c,t,'duplicate',True)
        # Out-of-order inference can join an open sequence only. Never
        # reopen a closed clip or change the most recent ordinal retroactively.
        earlier=self.last_confirmed is not None and c.first<self.last_confirmed
        if self.ended or (earlier and (not self.group or self.group[0][0]-c.first>10)):
            return self.discard(c,t,'closed_or_superseded')
        out=[]
        if self.group and c.first-self.group[-1][0]>10:
            out+=self.close()
        if not self.match:
            self.match=uuid4().hex
            self.last.clear()
            out.append(('match_start',dict(match=self.match,seconds=c.first,basis='ordinal')))
        self.state='Em partida'
        self.pending.pop(c.id)
        c.state='CONFIRMED'
        self.seen.add(n)
        self.frames.update(support)
        if not earlier:
            self.last_confirmed=c.first
            self.high=n
        self.count+=1
        self.total+=1
        seq=self.group[0][2] if self.group else uuid4().hex
        self.group.append((c.first,n,seq))
        self.group.sort()
        info=dict(c.details(t),match=self.match,sequence=seq,ordinal=n,
                  horizontal_glyphs=c.glyph,temporal_agreement=len(support)>1,
                  vision_agrees=c.visual==n,**c.evidence)
        if c.panel:
            info['panel']=dict(c.panel,state='confirmed',ordinal=n)
        out.append(('kill',info))
        return out

    def resolve(self,key,value,t):
        c=self.pending.get(key)
        if not c or not c.awaiting:
            return []
        c.awaiting=False
        # A later frame may bridge OCR alternatives in this same notification.
        # Require two distinct full labels, each linked to the requested set.
        linked=sum(value in labels and bool(c.requested & labels)
                   for labels in c.labels.values()) if type(value)==int else 0
        # A clipped leading digit can split a vertical banner into two
        # independent tracks. Only the model reading the original crop may
        # corroborate the complete label on the adjacent frame.
        if (type(value)==int and value in c.adjacent and not c.conflict and len(c.samples)==1
                and len(c.options)==1 and value not in self.seen
                and not self.seen.intersection(c.requested)):
            other,at=c.adjacent[value]
            if other not in self.frames and len(c.adjacent)==1 and not self.ended:
                c.samples[other]=(at,{value})
                c.complete.add(value)
                c.evidence['leading_digit_recovered']=True
                c.visual=value
                c.conflict=True
                return self.decide(c,t)+self.expire(t)
        if value is not None and (type(value)!=int or
                (value not in c.requested and not (c.region=='banner' and linked>=2))):
            return self.discard(c,t,'unsupported_visual',True)
        if value is None and (c.conflict or len(c.options)!=1) and not self.slashed_zero(c):
            return self.discard(c,t,'unresolved_visual')
        c.visual=value
        return self.decide(c,t)+self.expire(t)

    def feed(self,t,text,regions,visual=None,horizontal=None,panel=None,*,frame=None,review=False,metadata=None):
        self.request=None
        frame=t if frame is None else frame
        out=self.expire(t)
        if self.group and t-self.group[-1][0]>10 and not any(
                c.first-self.group[-1][0]<=10 for c in self.pending.values()):
            out+=self.close()
        text=' '.join(text.upper().split())
        if self.early and not self.match and re.search(EARLY,text) and not re.search(
                END+'|'+SKIP+'|'+SPECTATOR+r'|\bCANCEL\b',text):
            prior=self.prestart
            self.prestart=(t,frame)
            if prior and 0<t-prior[0]<=WINDOW and frame!=prior[1]:
                self.match=uuid4().hex
                self.last.clear()
                self.ended=False
                self.state='Preparação'
                self.prestart=None
                out.append(('match_start',dict(match=self.match,seconds=t,basis='preparation')))
            return out
        self.prestart=None
        deployment=bool(re.search(DEPLOY,text))
        end=bool(re.search(END,text))
        marker='deploy' if deployment else 'end' if end else None
        if marker:
            if marker!=self.transition:
                self.marker_frame=None
            if marker!=self.transition or t-self.last_marker>WINDOW:
                self.boundary=0
            if frame!=self.marker_frame and t>self.last_marker:
                self.boundary+=1
                self.marker_frame=frame
                self.last_marker=t
            self.transition=marker
            if self.boundary==2:
                if end and self.match and re.search('VICTORY|VITÓRIA',text):
                    out.append(('victory',dict(match=self.match,seconds=t)))
                # A lobby can contain several loading and landing screens.
                if deployment and self.match and not self.count:
                    out+=self.expire(t,True)
                else:
                    out+=self.finish(t)
                self.ended=end
            return out
        self.transition=None
        if re.search(SPECTATOR+'|'+SKIP,text):
            self.state='Menu / mapa'
            return out+self.expire(t,True)
        # BATTLE ROYALE also appears on loading screens with a Cancel button.
        if not self.match and re.search(START,text):
            self.match=uuid4().hex
            self.last.clear()
            self.ended=False
            out.append(('match_start',dict(match=self.match,seconds=t,basis='HUD')))
        self.state='Em partida' if self.match else 'À espera'
        if not self.ended:
            out+=self.sample(t,regions,visual,horizontal,panel,frame,review,metadata)
        for kind,pattern in MEDALS.items():
            if re.search(pattern,text):
                if t-self.last.get(kind,-100)>2:
                    out.append((kind,dict(seconds=t,match=self.match,sequence=self.group[0][2] if self.group else '')))
                self.last[kind] = t
        return out

    def sample(self,t,regions,visual,horizontal,panel,frame,review,metadata):
        # A crop, its threshold variants and the full frame are one observation.
        reads=[n for s in regions for n in numbers(s,'en')]
        opts=set(reads)
        strong=set(opts)
        if horizontal:
            opts.add(horizontal)
            strong.add(horizontal)
        if panel:
            if panel.get('ordinal'):
                opts.add(panel['ordinal'])
                strong.add(panel['ordinal'])
            else:
                opts.update(panel.get('options',[]))
        if not opts and panel:
            return []
        if not opts:
            opts={int(d) for s in regions for d,suffix in
                  re.findall(r'\b([1-9]\d{0,2})\s*(ST|ND|RD|TH)\b',s,re.I)
                  if numbers(d+suffix+' KILL')}
            if len(opts)!=1:
                return []
        if frame in self.frames or opts<=self.seen:
            return []
        region='adaptive' if panel else 'banner'
        if region=='banner' and not horizontal and strong==opts and len(opts)==1:
            n=next(iter(opts))
            for ticket in self.pending.values():
                if (ticket.region!='banner' or not ticket.awaiting or ticket.glyph
                        or len(ticket.requested)!=1 or frame in ticket.samples):
                    continue
                short=next(iter(ticket.requested))
                at=ticket.samples[ticket.request_frame][0]
                if (0<t-at<=.5 and ticket.labels[ticket.request_frame]=={short}
                        and len(str(n))==len(str(short))+1 and str(n).endswith(str(short))):
                    ticket.adjacent.setdefault(n,(frame,t))
        c=None
        out=[]
        for prev in reversed(list(self.pending.values())):
            if prev.region!=region or not 0<=t-prev.first<=WINDOW:
                continue
            if panel and not same_region(panel,prev.panel):
                continue
            if opts & prev.options:
                c=prev
                break
            if panel and not prev.awaiting:
                out+=self.discard(prev,t,'changed_label')
        # When a mixed reading connects two tracks, retain the review ticket
        # and both time series. Never merge two independent clean labels.
        if not panel and len(strong)>1:
            related=[p for p in self.pending.values() if p.region==region
                     and 0<=t-p.first<=WINDOW and strong & p.options]
            waiting=[p for p in related if p.awaiting]
            if len(waiting)==1:
                c=waiting[0]
                for other in related:
                    if (other is not c and other.conflict and not other.requested
                            and other.first>=c.first):
                        c.samples.update(other.samples)
                        c.labels.update(other.labels)
                        c.complete.update(other.complete)
                        out+=self.discard(other,t,'joined_review')
        if not c:
            c=Candidate(t,region,panel)
            self.pending[c.id]=c
        if frame in c.samples or any(at==t for at,_ in c.samples.values()):
            return out
        c.samples[frame]=(t,opts)
        c.labels[frame]=set(strong)
        c.complete.update(strong)
        if strong and not c.evidence:
            c.evidence=dict(metadata or {},ocr_reads=len(reads))
        if panel and not strong and opts and panel.get('options'):
            # Alternatives already passed the BAIXA word and suffix geometry gates.
            c.complete.update(opts)
        c.glyph |= bool(horizontal)
        c.conflict |= bool(panel and not strong) or len(c.options)>1 or bool(self.seen & opts)
        if c.complete:
            c.state='PENDING'
        if review and not c.requested and c.complete:
            c.awaiting=True
            c.requested=set(opts)
            c.request_frame=frame
            self.request=c.id
        if visual is not None and (strong or panel):
            if type(visual)!=int or visual not in opts:
                return out+self.discard(c,t,'unsupported_visual',True)
            c.visual=visual
        if panel:
            panel['state']=c.state.lower()
        result=self.decide(c,t)
        if panel:
            panel['state']=c.state.lower()
        return out+result
