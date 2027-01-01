"""Validated subtitle sidecars and source selection."""
from pathlib import Path
import re
from script_engine.subtitles import read_srt, validate_languages, validate_language
from script_engine.errors import EngineError
from script_engine.alignment import analyze, PairEvidence, same_playback_timing
from script_engine.storage import fingerprint, output_name
from .files import checked_path, file_hash
from .media_client import safe_local
from .embedded import ARTIFACT, media_tag

LANG={'ar':'ar','ara':'ar','arabic':'ar','en':'en','eng':'en','english':'en'}
FORMATS={'.srt','.ass','.ssa','.vtt','.sub','.sup','.idx'}
MEDIA_EXTENSIONS={'.mkv','.mp4','.avi','.mov','.wmv','.m4v','.ts','.webm','.mpg','.mpeg','.m2ts','.rmvb'}


_OUTPUT_TAIL=re.compile(r'\.ar\.([a-z0-9][a-z0-9_-]{0,31})(?:\.(\d+))?\.srt$',re.I)


def associated_sidecars(media,entries):
    """Associate normal and deterministically shortened publications with media."""
    stem=media.stem.casefold()
    media_files=[p for p in entries if p.suffix.lower() in MEDIA_EXTENSIONS]
    media_stems={p.stem.casefold() for p in media_files}
    same_stem=sum(p.stem.casefold()==stem for p in media_files)>1
    matched=[]
    for path in entries:
        if path.suffix.lower() not in FORMATS:
            continue
        possible=path.stem.casefold().split('.')
        owner=next(('.'.join(possible[:i]) for i in range(len(possible)-1,0,-1) if '.'.join(possible[:i]) in media_stems),None)
        if owner is not None:
            if owner==stem:
                matched.append(path)
            continue
        # Long versioned outputs can lose their original full basename.
        tail=_OUTPUT_TAIL.search(path.name)
        if not tail or not re.search(r'-[a-f0-9]{10}\.ar\.',path.name,re.I):
            continue
        suffix,number=tail.groups()
        if number and (len(number)>5 or not 2<=int(number)<=10000):
            continue
        version=int(number or 1)
        owners=set()
        for video in media_files:
            sources=[video.with_suffix('.ar.srt')]
            sources.extend(p for p in entries if p.suffix.lower()=='.srt' and p.stem.casefold().startswith(video.stem.casefold()+'.') and p!=path)
            for source in sources:
                if output_name(source,suffix,version).casefold()==path.name.casefold():
                    owners.add(video.stem.casefold())
                    break
        if owners=={stem}:
            matched.append(path)
    return matched,same_stem


def subtitle_tokens(media,path):
    if path.stem.casefold().startswith(media.stem.casefold()+'.'):
        return path.stem[len(media.stem)+1:].casefold().split('.')
    tail=_OUTPUT_TAIL.search(path.name)
    return ['ar',tail.group(1).casefold()]+([tail.group(2)] if tail.group(2) else [])


def enhanced_timing(candidate,candidates,parsed_files,*,exclude=None):
    """A compatible local source corroborates playback; otherwise retain structural evidence."""
    references=[r for r in candidates if r['name']!=exclude and r['valid'] and not r['enhanced'] and not r['forced'] and r['language'] in ('ar','en')]
    if not references:
        return 'structural-only'
    # Prefer Arabic-authoritative timing but accept an independently compatible
    # English source, including when the original Arabic track is missing.
    chosen=[r for r in references if r.get('selected') or r.get('manual_selected')]
    if any(same_playback_timing(candidate,parsed_files[r['name']]) for r in chosen or references):
        return 'reference'
    raise EngineError('incompatible_subtitles','Enhanced subtitle timing is incompatible with local references.')


def discover(media, roots, suffix, receipts, entries=None, *, choices=None, known_suffixes=(), adopted=()):
    candidates=[]
    parsed_files={}
    choices=choices or {}
    stem=media.stem
    if entries is None:
        entries=list(media.parent.iterdir())
    entries,shared_stem=associated_sidecars(media,entries)
    tag=None
    for path in sorted(entries,key=lambda p:p.name.casefold()):
        tokens=subtitle_tokens(media,path)
        tags=[part for token in tokens for part in re.split('[-_]',token)]
        language=next((LANG[t] for t in tags if t in LANG),None)
        enhanced=language=='ar' and (any(s in tokens for s in {suffix.casefold(),'noir',*known_suffixes}) or str(path) in receipts)
        item={'name':path.name,'language':language,'format':path.suffix.lower()[1:],
              'forced':'forced' in tags,'sdh':any(t in tags for t in ('hi','sdh','cc')),
              'enhanced':enhanced,'valid':False,'digest':None,
              'source':'embedded' if ARTIFACT.search(path.name) else 'upload' if 'custom' in tokens else 'external',
              'default':'default' in tokens}
        try:
            if shared_stem:
                raise EngineError('incompatible','Ambiguous media association.')
            artifact=ARTIFACT.search(path.name)
            if artifact:
                if tag is None:
                    tag=media_tag(media)
                if artifact.group(1)!=tag:
                    raise EngineError('source_changed','embedded_media_changed')
            if path.suffix.lower()!='.srt':
                raise EngineError('invalid_subtitle','Unsupported subtitle format.')
            checked_path(path,roots)
            parsed=read_srt(path)
            if language in ('ar','en'):
                validate_language(parsed,language)
            if item['enhanced'] and item['forced']:
                raise EngineError('incompatible','Forced subtitle cannot be an enhanced output.')
            item.update(valid=True,digest=parsed.sha256)
            parsed_files[item['name']]=parsed
        except (EngineError,OSError) as exc:
            item['reason']=str(exc) if isinstance(exc,EngineError) else 'Subtitle unavailable.'
        candidates.append(item)
        if len(candidates)>100:
            return 'ambiguous',None,candidates[:100]
    for adoption in adopted:
        matches=[r for r in candidates if r['valid'] and r['language']=='ar' and r['digest']==adoption['digest'] and r['name']==adoption['name']]
        if not matches:
            # Reconcile a renamed adoption only with unique fingerprint evidence.
            matches=[r for r in candidates if r['valid'] and r['language']=='ar' and not r['forced'] and r['digest']==adoption['digest']]
        if len(matches)==1:
            matches[0]['enhanced']=True
            matches[0]['adopted']=True
        elif len(matches)>1:
            for row in matches:
                if not row['enhanced']:
                    row.update(enhanced=True,valid=False,reason='Ambiguous adopted subtitle identity.')
    selected={}
    ambiguous=False
    invalid_choice=False
    def rank(row):
        embedded=row['source']=='embedded'
        return (embedded,row['sdh'],embedded and not row['default'])
    for lang in ('ar','en'):
        rows=[r for r in candidates if r['language']==lang and r['valid'] and not r['forced'] and not r['enhanced']]
        rows.sort(key=lambda r:(rank(r),r['name'].casefold()))
        choice=choices.get(lang)
        if choice:
            matches=[r for r in rows if r['name']==choice['name'] and r['digest']==choice['digest']]
            if len(matches)==1:
                selected[lang]=matches[0]
                continue
            matches=[r for r in rows if r["digest"]==choice["digest"]]
            if len(matches)==1:
                selected[lang]=matches[0]
                continue
            # A valid replacement at the same explicit path is a new source
            # observation. A removed/invalid selection requires owner action.
            replacement=[r for r in rows if r['name']==choice['name']]
            if len(replacement)==1:
                selected[lang]=replacement[0]
                continue
            invalid_choice=True
            continue
        if rows:
            best=[r for r in rows if rank(r)==rank(rows[0])]
            if len(best)==1:
                selected[lang]=best[0]
            else:
                ambiguous=True
    state='ambiguous' if ambiguous else ('ready' if len(selected)==2 else
             'both-missing' if not selected else 'arabic-missing' if 'ar' not in selected else 'english-missing')
    if state!='ready' and not ambiguous and any(r['format']!='srt' for r in candidates if r['language']):
        state='unsupported-format'
    if invalid_choice:
        state='selection-invalid'
    if shared_stem:
        state='ambiguous'
    pair=None
    if state=='ready':
        try:
            ar=parsed_files[selected['ar']['name']]
            en=parsed_files[selected['en']['name']]
            if ar.sha256!=selected['ar']['digest'] or en.sha256!=selected['en']['digest']:
                raise EngineError('source_changed','Subtitle changed while being read.')
            validate_languages(ar,en)
            analyze(ar,en,PairEvidence(True))
            pair={'id':fingerprint({'media':str(media),'ar':ar.sha256,'en':en.sha256,'arabic':selected['ar']['name'],'english':selected['en']['name']}),
                  'arabic':selected['ar']['name'],'english':selected['en']['name'],
                  'arabic_hash':ar.sha256,'english_hash':en.sha256}
        except (EngineError,OSError):
            state='incompatible'
            # Keep Arabic authoritative whenever a unique compatible English
            # embedded artifact can replace an unusable automatic sidecar.
            for language in ('en','ar'):
                if language in choices:
                    continue
                alternatives=[]
                for row in candidates:
                    if row['source']!='embedded' or row['language']!=language or not row['valid'] or row['forced'] or row['enhanced'] or row is selected[language]:
                        continue
                    ar=parsed_files[(row if language=='ar' else selected['ar'])['name']]
                    en=parsed_files[(row if language=='en' else selected['en'])['name']]
                    try:
                        validate_languages(ar,en)
                        analyze(ar,en,PairEvidence(True))
                        alternatives.append(row)
                    except EngineError:
                        continue
                if len(alternatives)==1:
                    selected[language]=alternatives[0]
                    ar=parsed_files[selected['ar']['name']]
                    en=parsed_files[selected['en']['name']]
                    pair={'id':fingerprint({'media':str(media),'ar':ar.sha256,'en':en.sha256,'arabic':selected['ar']['name'],'english':selected['en']['name']}),
                          'arabic':selected['ar']['name'],'english':selected['en']['name'],
                          'arabic_hash':ar.sha256,'english_hash':en.sha256}
                    state='ready'
                    break
    for item in selected.values():
        item['selected']=True
    outputs=[]
    for item in candidates:
        if not item['enhanced']:
            continue
        if item['valid']:
            try:
                item['timing_evidence']=enhanced_timing(parsed_files[item['name']],candidates,parsed_files,exclude=item['name'])
            except EngineError as exc:
                item.update(valid=False,reason=str(exc))
        if not item['valid']:
            item['output_status']='invalid'
            continue
        receipt=receipts.get(str(media.parent/item['name']))
        if item.get('adopted'):
            item['output_status']='adopted'
        elif receipt and receipt['sha256']==item['digest']:
            item['output_status']='verified'
        else:
            item['output_status']='recovered'
        outputs.append(item)
    for category in ('enhanced','ar','en'):
        choice=choices.get(category)
        if category=='enhanced':
            rows=outputs
            def revision(row):
                match=re.search(r'\.(\d+)\.srt$',row['name'],re.I)
                return (int(match.group(1)) if match else 1,row['name'].casefold())
            automatic=max(rows,key=revision,default=None)
        else:
            rows=[r for r in candidates if r['language']==category and r['valid'] and not r['enhanced'] and not r['forced']]
            automatic=selected.get(category)
        manual=None
        if choice and category!='enhanced' and category in selected:
            manual=selected[category]
            manual['manual_selected']=True
        elif choice and category=='enhanced':
            matches=[r for r in rows if r['digest']==choice['digest'] and r['name']==choice['name']]
            if not matches:
                matches=[r for r in rows if r['digest']==choice['digest']]
            if len(matches)==1:
                manual=matches[0]
                manual['manual_selected']=True
        current=manual or automatic
        if current:
            current['selected']=True
    if outputs:
        state='already-enhanced'
    elif any(r['enhanced'] for r in candidates) and state=='ready':
        state='output-unverified'
    return state,pair,candidates
