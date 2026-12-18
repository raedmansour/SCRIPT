"""External subtitle discovery. No media content is opened."""
from pathlib import Path
import re
from script_engine.subtitles import read_srt, validate_languages
from script_engine.errors import EngineError
from script_engine.alignment import analyze, PairEvidence
from script_engine.storage import fingerprint
from .files import checked_path, file_hash
from .media_client import safe_local

LANG={'ar':'ar','ara':'ar','arabic':'ar','en':'en','eng':'en','english':'en'}
FORMATS={'.srt','.ass','.ssa','.vtt','.sub','.sup','.idx'}
MEDIA_EXTENSIONS={'.mkv','.mp4','.avi','.mov','.wmv','.m4v','.ts','.webm','.mpg','.mpeg','.m2ts','.rmvb'}


def associated_sidecars(media,entries):
    """Associate a sidecar with the longest existing media stem in its folder."""
    stem=media.stem.casefold()
    media_stems={p.stem.casefold() for p in entries if p.suffix.lower() in MEDIA_EXTENSIONS}
    same_stem=sum(1 for p in entries if p.suffix.lower() in MEDIA_EXTENSIONS and p.stem.casefold()==stem)>1
    matched=[]
    for path in entries:
        if path.suffix.lower() not in FORMATS or not path.stem.casefold().startswith(stem+'.'):
            continue
        possible=path.stem.casefold().split('.')
        owner=next(('.'.join(possible[:i]) for i in range(len(possible)-1,0,-1) if '.'.join(possible[:i]) in media_stems),stem)
        if owner==stem:
            matched.append(path)
    return matched,same_stem


def discover(media, roots, suffix, receipts, entries=None, *, choices=None, known_suffixes=()):
    candidates=[]
    stem=media.stem
    if entries is None:
        entries=list(media.parent.iterdir())
    entries,shared_stem=associated_sidecars(media,entries)
    for path in sorted(entries,key=lambda p:p.name.casefold()):
        if path.suffix.lower() not in FORMATS or not path.stem.casefold().startswith(stem.casefold()+'.'):
            continue
        tokens=path.stem[len(stem)+1:].casefold().split('.')
        tags=[part for token in tokens for part in re.split('[-_]',token)]
        language=next((LANG[t] for t in tags if t in LANG),None)
        enhanced=language=='ar' and (any(s in tokens for s in {suffix.casefold(),'noir',*known_suffixes}) or str(path) in receipts)
        item={'name':path.name,'language':language,'format':path.suffix.lower()[1:],
              'forced':'forced' in tags,'sdh':any(t in tags for t in ('hi','sdh','cc')),
              'enhanced':enhanced,'valid':False,'digest':None}
        if path.suffix.lower()=='.srt':
            try:
                checked_path(path,roots)
                parsed=read_srt(path)
                item.update(valid=True,digest=parsed.sha256)
            except (EngineError,OSError):
                pass
        candidates.append(item)
        if len(candidates)>100:
            return 'ambiguous',None,candidates[:100]
    selected={}
    ambiguous=False
    invalid_selection=False
    for lang in ('ar','en'):
        rows=[r for r in candidates if r['language']==lang and r['valid'] and not r['forced'] and not r['enhanced']]
        rows.sort(key=lambda r:(r['sdh'],r['name'].casefold()))
        choice=(choices or {}).get(lang)
        if choice:
            matches=[r for r in rows if r['name']==choice['name'] and r['digest']==choice['digest']]
            if len(matches)==1:
                selected[lang]=matches[0]
            else:
                invalid_selection=True
            continue
        if rows:
            best=[r for r in rows if r['sdh']==rows[0]['sdh']]
            if len(best)==1:
                selected[lang]=best[0]
            else:
                ambiguous=True
    state='ambiguous' if ambiguous else ('ready' if len(selected)==2 else
             'both-missing' if not selected else 'arabic-missing' if 'ar' not in selected else 'english-missing')
    if state!='ready' and not ambiguous and any(r['format']!='srt' for r in candidates if r['language']):
        state='unsupported-format'
    if invalid_selection:
        state='selection-invalid'
    if shared_stem:
        state='ambiguous'
    pair=None
    if state=='ready':
        try:
            ar=read_srt(media.parent/selected['ar']['name'])
            en=read_srt(media.parent/selected['en']['name'])
            if ar.sha256!=selected['ar']['digest'] or en.sha256!=selected['en']['digest']:
                raise EngineError('source_changed','Subtitle changed while being read.')
            validate_languages(ar,en)
            analyze(ar,en,PairEvidence(True))
            pair={'id':fingerprint({'media':str(media),'ar':ar.sha256,'en':en.sha256}),
                  'arabic':selected['ar']['name'],'english':selected['en']['name'],
                  'arabic_hash':ar.sha256,'english_hash':en.sha256}
        except (EngineError,OSError):
            state='incompatible'
    for item in candidates:
        if item['enhanced']:
            receipt=receipts.get(str(media.parent/item['name']))
            if receipt and receipt['sha256']==item['digest']:
                item['output_status']='verified' if pair and receipt.get('hashes')==[pair['arabic_hash'],pair['english_hash']] else 'stale'
            else:
                item['output_status']='unverified'
    outputs=[r['output_status'] for r in candidates if r['enhanced']]
    if state=='ready' and outputs:
        state='already-enhanced' if 'verified' in outputs else 'enhanced-stale' if 'stale' in outputs else 'output-unverified'
    return state,pair,candidates
