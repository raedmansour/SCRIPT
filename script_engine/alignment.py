"""Bilingual timing analysis, connected overlap groups, and conservative attribution."""
from __future__ import annotations
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
from statistics import median

from .errors import EngineError, ErrorCode
from .subtitles import Cue, Subtitle, format_time, speaker_turns, validate_languages

# Common PAL/film/NTSC conversion ratios, plus unchanged timing. Values are not episode-specific.
_RATES=(1.,25*1001/24000,24000/(25*1001),25/24,24/25,1001/1000,1000/1001)


@dataclass(frozen=True)
class Anchor:
    arabic_id: str
    english_id: str


@dataclass(frozen=True)
class PairEvidence:
    """Trusted caller's media identity confirmation and optional verified dialogue anchors."""
    identity_confirmed: bool = False
    anchors: tuple[Anchor,...] = ()


@dataclass(frozen=True)
class Timeline:
    scale: float
    offset_ms: float
    reliable_conversion: bool
    evidence: str
    start_match_ratio: float
    arabic_match_ratio: float
    english_match_ratio: float
    max_anchor_residual_ms: float | None = None

    def english_ms(self, arabic_ms: int) -> float:
        return arabic_ms*self.scale+self.offset_ms

    def arabic_ms(self, english_ms: int) -> int:
        return int(((Decimal(english_ms)-Decimal(str(self.offset_ms)))/Decimal(str(self.scale))).quantize(Decimal('1'),rounding=ROUND_HALF_UP))


@dataclass(frozen=True)
class Edge:
    arabic_id: str
    english_id: str
    arabic_coverage: float
    english_coverage: float


@dataclass(frozen=True)
class Group:
    arabic_ids: tuple[str,...]
    english_ids: tuple[str,...]

    @property
    def shape(self) -> str:
        return f'{len(self.arabic_ids)}:{len(self.english_ids)}'


@dataclass(frozen=True)
class Attribution:
    arabic_id: str
    english_ids: tuple[str,...]
    english: str = field(repr=False)
    method: str
    group_ids: tuple[str,...] = ()


@dataclass(frozen=True)
class Discrepancy:
    language: str
    cue_id: str
    timestamp: str
    text: str = field(repr=False)
    category: str = 'unmatched_spoken_or_unclassified'


@dataclass(frozen=True)
class Alignment:
    timeline: Timeline
    edges: tuple[Edge,...]
    groups: tuple[Group,...]
    attributions: tuple[Attribution,...]
    discrepancies: tuple[Discrepancy,...]

    def english_for_arabic(self) -> dict[str,tuple[str,...]]:
        result=defaultdict(list)
        for edge in self.edges:result[edge.arabic_id].append(edge.english_id)
        return {key:tuple(value) for key,value in result.items()}

    def arabic_for_english(self) -> dict[str,tuple[str,...]]:
        result=defaultdict(list)
        for edge in self.edges:result[edge.english_id].append(edge.arabic_id)
        return {key:tuple(value) for key,value in result.items()}


def _nearest(sorted_values, value):
    i=bisect_left(sorted_values,value)
    options=sorted_values[max(0,i-1):min(len(sorted_values),i+1)]
    return min(options,key=lambda x:abs(x-value))


def _score(a,e,scale,offset):
    transformed=sorted(x*scale+offset for x in a)
    a_hit=sum(abs(_nearest(e,x)-x)<=350 for x in transformed)/len(a)
    e_hit=sum(abs(_nearest(transformed,x)-x)<=350 for x in e)/len(e)
    return (a_hit+e_hit)/2


def _automatic(a,e):
    # Use deterministic start-event correlation. It is corroborating timing evidence,
    # never a proof that two transcripts describe the same media.
    sample=a[::max(1,len(a)//300)]
    candidates=[]
    for rate in _RATES:
        bins=Counter()
        for start in sample:
            target=start*rate
            for other in e[bisect_left(e,target-120_000):bisect_right(e,target+120_000)]:
                bins[round((other-target)/500)]+=1
        for key,_ in bins.most_common(5):
            rough=key*500
            differences=[_nearest(e,start*rate+rough)-start*rate for start in sample]
            near=[d for d in differences if abs(d-rough)<=500]
            offset=float(median(near)) if near else float(rough)
            candidates.append((_score(a,e,rate,offset),rate,offset))
    if not candidates:return 1.,0.,0.,False
    best=max(candidates,key=lambda t:(t[0],-abs(t[1]-1),-abs(t[2])))
    score,rate,offset=best
    alternatives=[other for other in candidates if max(abs((other[1]-rate)*x+other[2]-offset) for x in (a[0],a[-1]))>750]
    margin=score-max((other[0] for other in alternatives),default=0.)
    # Verify support throughout the timeline, not solely one matching scene.
    segments=[a[i*len(a)//3:(i+1)*len(a)//3] for i in range(3)]
    distributed=all(part and sum(abs(_nearest(e,x*rate+offset)-(x*rate+offset))<=500 for x in part)/len(part)>=.35 for part in segments)
    reliable=len(a)>=12 and len(e)>=12 and a[-1]-a[0]>=30_000 and score>=.45 and margin>=.025 and distributed
    return rate,offset,score,reliable


def _speech_intervals(cues):
    """Join adjacent dialogue slots into boundary events, independent of segmentation."""
    intervals=[]
    for cue in cues:
        if not cue.speech:
            continue
        if intervals and cue.start_ms<=intervals[-1][1]+200:
            intervals[-1]=(intervals[-1][0],max(intervals[-1][1],cue.end_ms))
        else:
            intervals.append((cue.start_ms,cue.end_ms))
    return tuple(intervals)


def _boundary_score(a,e,scale,offset):
    # A distinct start and end match is stronger evidence than a cue's overlap
    # alone. Match each boundary at most once and penalize unmatched tracks.
    def ratio(left,right):
        i=j=hits=0
        while i<len(left) and j<len(right):
            delta=left[i]*scale+offset-right[j]
            if abs(delta)<=500:
                hits+=1;i+=1;j+=1
            elif delta<0:i+=1
            else:j+=1
        return 2*hits/(len(left)+len(right))
    return (ratio([x[0] for x in a],[x[0] for x in e])+
            ratio(sorted(x[1] for x in a),sorted(x[1] for x in e)))/2


def _boundary_anchors(a,e):
    """Find bounded local three-event patterns independent of global offset."""
    starts_a=[x[0] for x in a];starts_e=[x[0] for x in e]
    step=max(1,(len(a)-2+119)//120)
    matches=[]
    for i in range(1,len(a)-1,step):
        x=starts_a[i]
        span=starts_a[i+1]-starts_a[i-1]
        if span<2000:continue
        lo=max(1,bisect_left(starts_e,.94*x-120_000))
        hi=min(len(e)-1,bisect_right(starts_e,1.06*x+120_000))
        local=[]
        for j in range(lo,hi):
            y=starts_e[j]
            scale=(starts_e[j+1]-starts_e[j-1])/span
            if not .94<=scale<=1.06:continue
            residual=abs((y-starts_e[j-1])-scale*(x-starts_a[i-1]))
            duration=abs((e[j][1]-y)-scale*(a[i][1]-x))
            if residual<=500 and duration<=max(750,(a[i][1]-x)*.5):
                local.append((residual+duration*.25,x,y))
        # Retain at most two plausible local patterns. Distant, distributed
        # corroboration decides which, if any, is the corresponding dialogue.
        matches.extend(sorted(local)[:2])
    return matches


def _drift_fit(a,e,legacy):
    """Infer a bounded affine transform from widely separated speech boundaries."""
    if len(a)<8 or len(e)<8 or a[-1][0]-a[0][0]<30_000:
        return None
    span=a[-1][0]-a[0][0]
    observations=_boundary_anchors(a,e)
    early=sorted(q for q in observations if q[1]<=a[0][0]+span/3)[:12]
    late=sorted(q for q in observations if q[1]>=a[0][0]+span*2/3)[:12]
    candidates={(1.,0.),legacy}
    for _,x1,y1 in early:
        for _,x2,y2 in late:
            if x2-x1<span*.4:continue
            rate=(y2-y1)/(x2-x1)
            offset=y1-rate*x1
            if .94<=rate<=1.06 and abs(offset)<=120_000:
                candidates.add((rate,offset))
    ranked=sorted(((_boundary_score(a,e,rate,offset),rate,offset) for rate,offset in candidates),
                  key=lambda row:(row[0],-abs(row[1]-1),-abs(row[2])),reverse=True)
    score,rate,offset=ranked[0]
    competing=[value for value,r,o in ranked[1:] if max(abs((r-rate)*x+o-offset) for x in (a[0][0],a[-1][0]))>750]
    if score<.72 or score-max(competing,default=0.)<.05:
        return None
    starts=[x[0] for x in e];ends=sorted(x[1] for x in e)
    parts=[a[i*len(a)//3:(i+1)*len(a)//3] for i in range(3)]
    # Both ends of dialogue islands must agree in every third of the track.
    if any(sum(abs(_nearest(starts,x*rate+offset)-x*rate-offset)<=500 and
               abs(_nearest(ends,y*rate+offset)-y*rate-offset)<=700
               for x,y in part)/len(part)<.5 for part in parts):
        return None
    return rate,offset,score


def _anchor_fit(arabic,english,anchors):
    aa={c.id:c for c in arabic};ee={c.id:c for c in english}
    try:points=sorted((aa[x.arabic_id].start_ms,ee[x.english_id].start_ms) for x in anchors)
    except KeyError:raise EngineError(ErrorCode.INCOMPATIBLE,'A verified anchor refers to an unknown cue.') from None
    if len(points)<3 or len(set(points))!=len(points) or any(a[0]>=b[0] or a[1]>=b[1] for a,b in zip(points,points[1:])) or points[-1][0]-points[0][0]<max(10_000,(arabic[-1].end_ms-arabic[0].start_ms)*.2):
        raise EngineError(ErrorCode.INCOMPATIBLE,'Verified timing anchors are insufficient or inconsistent.')
    fit=median((b[1]-a[1])/(b[0]-a[0]) for i,a in enumerate(points) for b in points[i+1:])
    def residual(rate):
        offset=median(y-rate*x for x,y in points)
        errors=[abs(y-rate*x-offset) for x,y in points]
        return median(errors),max(errors),rate,float(offset)
    candidates=[residual(rate) for rate in _RATES if abs(rate-fit)<.003]
    best=min(candidates,default=residual(fit))
    if best[0]>500 or best[1]>2500 or not .8<=best[2]<=1.25:
        raise EngineError(ErrorCode.INCOMPATIBLE,'Verified anchors do not support one consistent timing transform.')
    return best[2],best[3],best[1]


def _edges(arabic,english,scale,offset):
    result=[];first=0
    for a in arabic:
        start,end=a.start_ms*scale+offset,a.end_ms*scale+offset
        while first<len(english) and english[first].end_ms<=start:first+=1
        for index in range(first,len(english)):
            e=english[index]
            if e.start_ms>=end:break
            overlap=min(end,e.end_ms)-max(start,e.start_ms)
            if overlap>=150 and overlap/min(end-start,e.end_ms-e.start_ms)>=.15:
                result.append(Edge(a.id,e.id,overlap/(end-start),overlap/(e.end_ms-e.start_ms)))
    return tuple(result)



def same_playback_timing(candidate: Subtitle, reference: Subtitle) -> bool:
    """Compare two local tracks on the media clock without inferring a retiming."""
    a,e=candidate.cues,reference.cues
    if [(c.start_ms,c.end_ms) for c in a]==[(c.start_ms,c.end_ms) for c in e]:
        return True
    edges=_edges(a,e,1.,0.)
    coverage=min(len({edge.arabic_id for edge in edges})/len(a),
                 len({edge.english_id for edge in edges})/len(e))
    return coverage>=.70 and _score([q.start_ms for q in a],[q.start_ms for q in e],1.,0.)>=.30

def _groups(arabic,english,edges):
    a_to_e=defaultdict(list);e_to_a=defaultdict(list)
    for edge in edges:a_to_e[edge.arabic_id].append(edge.english_id);e_to_a[edge.english_id].append(edge.arabic_id)
    a_order={c.id:i for i,c in enumerate(arabic)};e_order={c.id:i for i,c in enumerate(english)}
    seen_a=set();seen_e=set();groups=[]
    for c in arabic:
        if c.id in seen_a:continue
        aa=set();ee=set();todo=[('a',c.id)]
        while todo:
            side,i=todo.pop()
            if side=='a' and i not in aa:
                aa.add(i);todo.extend(('e',x) for x in a_to_e[i])
            elif side=='e' and i not in ee:
                ee.add(i);todo.extend(('a',x) for x in e_to_a[i])
        seen_a.update(aa);seen_e.update(ee);groups.append(Group(tuple(sorted(aa,key=a_order.get)),tuple(sorted(ee,key=e_order.get))))
    groups.extend(Group((),(c.id,)) for c in english if c.id not in seen_e)
    return tuple(groups)


def _attributions(groups,edges,arabic,english,timeline):
    aa={c.id:c for c in arabic};ee={c.id:c for c in english};by={(e.arabic_id,e.english_id):e for e in edges};result=[]
    for g in groups:
        if len(g.arabic_ids)==len(g.english_ids)==1:
            a,e=aa[g.arabic_ids[0]],ee[g.english_ids[0]];edge=by[a.id,e.id]
            coverage=min(edge.arabic_coverage,edge.english_coverage)
            # A single, uncontested slot may have different display duration.
            # Accept a contained interval only with strongly corroborated timing
            # and agreement at a dialogue boundary.
            contained=(timeline.reliable_conversion and coverage>=.33 and
                       max(edge.arabic_coverage,edge.english_coverage)>=.85 and
                       min(abs(timeline.english_ms(a.start_ms)-e.start_ms),
                           abs(timeline.english_ms(a.end_ms)-e.end_ms))<=400)
            if a.speech and e.speech and a.speech_turns==e.speech_turns and (coverage>=.55 or contained):
                result.append(Attribution(a.id,(e.id,),e.speech,'one-to-one'))
        elif len(g.arabic_ids)==2 and len(g.english_ids)==1:
            e=ee[g.english_ids[0]];lines=e.speech.splitlines();sources=[aa[i] for i in g.arabic_ids]
            if len(lines)==2 and e.speech_turns==2 and all(a.speech and a.speech_turns==1 and by[a.id,e.id].arabic_coverage>=.55 for a in sources):
                result.extend(Attribution(a.id,(e.id,),lines[i], 'explicit-turn-split') for i,a in enumerate(sources))
        elif len(g.arabic_ids)==1 and len(g.english_ids)==2:
            a=aa[g.arabic_ids[0]];sources=[ee[i] for i in g.english_ids]
            if a.speech_turns==2 and all(e.speech and e.speech_turns==1 and by[a.id,e.id].english_coverage>=.55 for e in sources):
                text='\n'.join('- '+' '.join(e.speech.splitlines()).lstrip('-â€“â€” ') for e in sources)
                result.append(Attribution(a.id,g.english_ids,text,'explicit-turn-merge'))
    return tuple(result)


def contextual_attributions(alignment: Alignment,arabic: Subtitle,english: Subtitle,max_group_size: int):
    """Offer complete, tightly aligned groups as shared evidence.

    Individual split/merge attribution remains preferred. Timing alone cannot
    identify speakers or divide a sentence among several slots, so the model
    must validate the existing allocation against the whole reference group.
    """
    aa={c.id:c for c in arabic.cues};ee={c.id:c for c in english.cues}
    indices_a={c.id:i for i,c in enumerate(arabic.cues)}
    indices_e={c.id:i for i,c in enumerate(english.cues)}
    edges={(edge.arabic_id,edge.english_id):edge for edge in alignment.edges}
    selected={a.arabic_id for a in alignment.attributions};result=[]
    if not alignment.timeline.reliable_conversion:
        return ()
    for group in alignment.groups:
        if not group.arabic_ids or not group.english_ids or group.shape=='1:1' or len(group.arabic_ids)>max_group_size or selected.intersection(group.arabic_ids):
            continue
        ar=[aa[i] for i in group.arabic_ids];en=[ee[i] for i in group.english_ids]
        if not all(c.speech and c.speech_turns<=2 for c in ar+en):continue
        extra_ar=sum(c.speech_turns-1 for c in ar)
        extra_en=sum(c.speech_turns-1 for c in en)
        # Mixed-turn groups need independent explicit turn evidence on both
        # tracks, in addition to the usual timing and continuity checks. Equal
        # counts corroborate a shared reference, not individual speaker identity.
        if extra_ar!=extra_en or (extra_ar and len(ar)<2):continue
        if any(indices_a[b.id]!=indices_a[a.id]+1 for a,b in zip(ar,ar[1:])) or any(indices_e[b.id]!=indices_e[a.id]+1 for a,b in zip(en,en[1:])):continue
        coverage_a=[sum(edges[a.id,e.id].arabic_coverage for e in en if (a.id,e.id) in edges) for a in ar]
        coverage_e=[sum(edges[a.id,e.id].english_coverage for a in ar if (a.id,e.id) in edges) for e in en]
        # Require most of every slot to be covered and corroborating group
        # boundaries; a neighboring cue or incidental overlap is insufficient.
        if min(coverage_a+coverage_e)<.65:continue
        timeline=alignment.timeline
        if abs(timeline.english_ms(ar[0].start_ms)-en[0].start_ms)>750 or abs(timeline.english_ms(ar[-1].end_ms)-en[-1].end_ms)>750:continue
        reference='\n'.join(c.speech for c in en)
        method='contextual-merge' if len(ar)==1 else 'contextual-turn-group' if extra_ar else 'contextual-group'
        group_ids=group.arabic_ids if len(ar)>1 else ()
        result.extend(Attribution(c.id,group.english_ids,reference,method,group_ids) for c in ar)
    return tuple(result)


def analyze(arabic: Subtitle,english: Subtitle,evidence: PairEvidence) -> Alignment:
    validate_languages(arabic,english)
    if not evidence.identity_confirmed and not evidence.anchors:
        raise EngineError(ErrorCode.INCOMPATIBLE,'Media identity or verified dialogue anchors are required to confirm this pair.')
    a,e=arabic.cues,english.cues
    spoken_a=tuple(c for c in a if c.speech);spoken_e=tuple(c for c in e if c.speech)
    if not spoken_a or not spoken_e:
        raise EngineError(ErrorCode.INCOMPATIBLE,'Both subtitles must contain identifiable dialogue.')
    starts_a=[c.start_ms for c in spoken_a];starts_e=[c.start_ms for c in spoken_e]
    if evidence.anchors:
        scale,offset,residual=_anchor_fit(a,e,evidence.anchors)
        score=_score(starts_a,starts_e,scale,offset);reliable=True;basis='verified-dialogue-anchors'
    else:
        scale,offset,score,reliable=_automatic(starts_a,starts_e)
        residual=None;basis='start-event-correlation'
    captions_a=tuple(c for c in a if not c.speech);captions_e=tuple(c for c in e if not c.speech)
    def evidence_for(rate,shift):
        links=_edges(spoken_a,spoken_e,rate,shift)
        matched_a={x.arabic_id for x in links};matched_e={x.english_id for x in links}
        # A translated caption may have no recognizable label on the other
        # track. Exclude it from the dialogue coverage denominator only if it
        # has no spoken match and strongly agrees with an explicit caption.
        caption_only_a={edge.arabic_id for edge in _edges(spoken_a,captions_e,rate,shift)
                        if edge.arabic_id not in matched_a and min(edge.arabic_coverage,edge.english_coverage)>=.8}
        caption_only_e={edge.english_id for edge in _edges(captions_a,spoken_e,rate,shift)
                        if edge.english_id not in matched_e and min(edge.arabic_coverage,edge.english_coverage)>=.8}
        return links,matched_a,matched_e,len(matched_a)/max(1,len(spoken_a)-len(caption_only_a)),len(matched_e)/max(1,len(spoken_e)-len(caption_only_e))
    edges,matched_a,matched_e,ar_ratio,en_ratio=evidence_for(scale,offset)
    boundary_verified=False
    if not evidence.anchors and (not reliable or min(ar_ratio,en_ratio)<.85 or score<.65):
        islands_a=_speech_intervals(spoken_a);islands_e=_speech_intervals(spoken_e)
        legacy_boundary=_boundary_score(islands_a,islands_e,scale,offset)
        drift=_drift_fit(islands_a,islands_e,(scale,offset))
        departure=max(abs((scale-1)*x+offset) for x in (starts_a[0],starts_a[-1]))
        if drift is not None and (drift[2]>legacy_boundary+.04 or
                                  not reliable and (departure>1500 or min(ar_ratio,en_ratio)<.70 or score<.30)):
            rate,shift,boundary=drift
            candidate=evidence_for(rate,shift)
            if min(candidate[3:])>=.70:
                scale,offset=rate,shift
                edges,matched_a,matched_e,ar_ratio,en_ratio=candidate
                score=_score(starts_a,starts_e,scale,offset)
                reliable=True;basis='speech-boundary-correlation';boundary_verified=True
        # Do not apply a substantial uncorroborated retiming merely because an
        # incidental cluster of starts happened to score highest.
        departure=max(abs((scale-1)*x+offset) for x in (starts_a[0],starts_a[-1]))
        if not reliable and departure>1500:
            scale,offset=1.,0.
            score=_score(starts_a,starts_e,scale,offset)
            edges,matched_a,matched_e,ar_ratio,en_ratio=evidence_for(scale,offset)
    if min(ar_ratio,en_ratio)<.70 or (not evidence.anchors and not boundary_verified and score<.30):
        raise EngineError(ErrorCode.INCOMPATIBLE,'Insufficient corroborated bilingual timing agreement for safe processing.')
    timeline=Timeline(scale,offset,reliable,basis,score,ar_ratio,en_ratio,residual)
    groups=_groups(a,e,edges)
    discrepancies=tuple(Discrepancy(lang,c.id,c.timestamp,c.text,'unmatched_spoken_or_unclassified' if c.speech else 'non-dialogue') for lang,cues,matched in [('arabic',a,matched_a),('english',e,matched_e)] for c in cues if c.id not in matched)
    return Alignment(timeline,edges,groups,_attributions(groups,edges,a,e,timeline),discrepancies)


def converted_cues(english: Subtitle,timeline: Timeline) -> tuple[Cue,...]:
    if not timeline.reliable_conversion:
        raise EngineError(ErrorCode.INCOMPATIBLE,'Timeline conversion requires reliable timing evidence.')
    if english.overlaps:
        raise EngineError(ErrorCode.INCOMPATIBLE,'Converted timing requires a non-overlapping English reference.')
    result=[];end_previous=-1
    for c in english.cues:
        start,end=timeline.arabic_ms(c.start_ms),timeline.arabic_ms(c.end_ms)
        if start<0 or end<=start or start<end_previous:
            raise EngineError(ErrorCode.INCOMPATIBLE,'Converted timestamps introduce invalid intervals or overlaps.')
        result.append(Cue(c.id,f'{format_time(start)} --> {format_time(end)}',start,end,c.text));end_previous=end
    return tuple(result)
