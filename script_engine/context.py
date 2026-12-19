"""Bounded, verbatim bilingual evidence indexed once per subtitle pair."""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import defaultdict
from dataclasses import dataclass
import re

from .subtitles import Cue, strip_style


def _terms(text):
    # Parenthesized Arabic names and distinctive capitalized English words or
    # phrases inside sentences are retrieval keys, never inferred identities.
    matches=re.findall(r'\(([^()\n]{2,45})\)|(?<![\w.?!])([A-Z][a-z]{2,}(?:[ -][A-Z][a-z]{2,})*)',text)
    names={term.casefold() for match in matches for term in match
           if term and (' ' in term or '('+term+')' in text or re.search(r'\w[ ,]+\b'+re.escape(term)+r'\b',text))}
    phrases={phrase.casefold() for phrase in re.findall(r'(?<![A-Za-z])(?=([A-Za-z]{4,} [A-Za-z]{4,})(?![A-Za-z]))',text)}
    return names|phrases


@dataclass(frozen=True)
class Event:
    cue: Cue
    start: int
    end: int

    def row(self):
        return {'id':self.cue.id,'ms':[self.start,self.end],'dialogue':self.cue.speech,'turns':self.cue.speech_turns,
                **({'source_label_evidence':strip_style(self.cue.text)} if self.cue.speech!=self.cue.dialogue else {})}


class DocumentContext:
    def __init__(self,arabic,english,alignment,arabic_clock):
        transform=alignment.timeline
        self.reliable_timeline=transform.reliable_conversion
        self.arabic=tuple(Event(c,c.start_ms if arabic_clock else round(transform.english_ms(c.start_ms)),c.end_ms if arabic_clock else round(transform.english_ms(c.end_ms))) for c in arabic.cues if c.speech)
        self.english=tuple(Event(c,transform.arabic_ms(c.start_ms) if arabic_clock else c.start_ms,transform.arabic_ms(c.end_ms) if arabic_clock else c.end_ms) for c in english.cues if c.speech)
        self.starts={side:tuple(e.start for e in events) for side,events in self.tracks()}
        en={e.cue.id:e for e in self.english};ar={e.cue.id:e for e in self.arabic}
        self.english_by_id=en
        index=defaultdict(list)
        for a in alignment.attributions:
            if a.method!='one-to-one' or a.arabic_id not in ar or a.english_ids[0] not in en:continue
            left,right=ar[a.arabic_id],en[a.english_ids[0]]
            for term in sorted(_terms(left.cue.speech+' '+right.cue.speech)):
                index[term].append((left,right))
        self.recurring={term:tuple(pairs) for term,pairs in index.items() if len(pairs)>1}

    def tracks(self):
        return (('arabic',self.arabic),('english',self.english))

    def window(self,first,last,count,excluded):
        result={}
        for side,events in self.tracks():
            starts=self.starts[side]
            lo=bisect_left(starts,first-25_000);hi=bisect_right(starts,last+25_000)
            nearby=[e for e in events[lo:hi] if e.cue.id not in excluded.get(side,set())]
            before=[e for e in nearby if e.end<=first];after=[e for e in nearby if e.start>=last]
            inside=[e for e in nearby if e.end>first and e.start<last]
            def connected(events,edge,reverse):
                selected=[]
                for e in events:
                    if len(selected)>=count or (edge-e.end if reverse else e.start-edge)>4500:break
                    selected.append(e);edge=e.start if reverse else e.end
                return selected
            # Keep nearby gaps and unmatched source speech as context only.
            selected=connected(reversed(before),first,True)+inside[:2*count]+connected(after,last,False)
            result[side]=[e.row() for e in sorted(selected,key=lambda e:(e.start,e.end))]
        return result

    def references(self,dialogue,first,last):
        result=[];seen=set()
        for term in sorted(_terms(dialogue),key=lambda term:(len(self.recurring.get(term,())) or 10000,-len(term),term)):
            pairs=self.recurring.get(term,())
            distant=[pair for pair in pairs if pair[0].end<first-25_000 or pair[0].start>last+25_000]
            if not distant:continue
            pair=min(distant,key=lambda p:min(abs(p[0].end-first),abs(p[0].start-last)))
            if pair[0].cue.id in seen:continue
            seen.add(pair[0].cue.id)
            result.append({'repeated_text':term,'arabic':pair[0].row(),'english':pair[1].row()})
            if len(result)==2:break
        return result
