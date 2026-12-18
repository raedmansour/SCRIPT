"""Generate Stage 00.01 measured performance and comparative evidence."""
import collections
import csv
import json
import statistics

import stage00 as s
import stage00_01 as lab

OUT=lab.OUT


def metrics(path):
    rows=[json.loads(x) for x in path.read_text('utf8').splitlines()]
    if not rows:return None
    successful=[r for r in rows if r['error'] is None]
    speeds=[r['metrics']['eval_count']/(r['metrics']['eval_duration']/1e9) for r in rows if r['metrics'].get('eval_duration') and r['metrics'].get('eval_count')]
    peaks=[r['memory_peak'] for r in rows if r['memory_peak']]
    placed=[r['placement'] for r in rows if r.get('placement') and r['placement'].get('size')]
    warm=[r for r in rows if (r['metrics'].get('load_duration') or 0)<2e9]
    return {'file':path.name,'model':rows[0]['model'],'attempts':len(rows),'successful_attempts':len(successful),'invalid_attempts':len(rows)-len(successful),'retries':sum(r['attempt']>1 for r in rows),'wall_seconds':round(sum(r['wall_seconds'] for r in rows),2),'median_generated_tokens_per_second':round(statistics.median(speeds),2) if speeds else None,'peak_gpu_mib':max((p['gpu_mib'] for p in peaks),default=None),'peak_system_ram_mib':max((p['system_ram_used_mib'] for p in peaks),default=None),'peak_gpu_util_pct':max((p['gpu_util_pct'] for p in peaks),default=None),'minimum_model_gpu_placement_percent':round(min((p['size_vram']/p['size']*100 for p in placed),default=0),2),'warm_wall_seconds':round(sum(r['wall_seconds'] for r in warm),2),'warm_attempts':len(warm)}


def main():
    _,ar,en=s.load(); aa={c.id:c for c in ar}; ee={c.id:c for c in en}
    paths=sorted(OUT.glob('*.jsonl'));perf=[m for p in paths if (m:=metrics(p))];lab.dump(OUT/'performance.json',perf)
    models=[m for m in lab.MODELS if (OUT/(lab.tag(m)+'-C-D.json')).exists()]
    records={}; summaries={}
    for model in models:
        tag=lab.tag(model);c=lab.read(OUT/(tag+'-C-D.json'),[]);e=lab.read(OUT/(tag+'-E.json'),[]);emap={r['id']:r for r in e}
        perfrow=next((m for m in perf if m['file']==tag+'-translation.jsonl'),None)
        summary={'C_and_D':{},'E':{}}
        for subset in ('reused','held-out','all'):
            cs=[r for r in c if subset=='all' or r['subset']==subset];es=[r for r in e if subset=='all' or r['subset']==subset]
            summary['C_and_D'][subset]={'cues':len(cs),'valid':sum(r['text'] is not None for r in cs),'draft_valid':sum(r['draft'] is not None for r in cs),'existing_retained':sum(r['basis']!='translated' for r in cs),'invalid_ids':[r['id'] for r in cs if r['text'] is None]}
            summary['E'][subset]={'cues':len(es),'changed':sum(r['text']!=r['original'] for r in es),'model_decisions':dict(collections.Counter(r['decision'].get('decision','missing') for r in es)),'effective_decisions':dict(collections.Counter(r.get('effective_decision','missing') for r in es)),'blocked_replacements':sum(bool(r.get('guard_reason')) for r in es)}
        if perfrow and c:
            raw=[json.loads(l) for l in (OUT/(tag+'-translation.jsonl')).read_text('utf8').splitlines()]
            warm=[r for r in raw if (r['metrics'].get('load_duration') or 0)<2e9]
            cold=[r for r in raw if r not in warm]
            warm_ids={r['label'].split('/')[1] for r in warm};cold_ids={r['label'].split('/')[1] for r in cold}
            count=len(warm_ids-cold_ids)
            if count:
                warm_s=sum(r['wall_seconds'] for r in warm if r['label'].split('/')[1] not in cold_ids)
                rate=warm_s/count
                cold_s=max(0,sum(r['wall_seconds'] for r in raw if r['label'].split('/')[1] in cold_ids)-len(cold_ids)*rate)
                summary['estimated_786_translation_seconds']=round(rate*786+cold_s,1)
        summaries[model]=summary
        for r in c:
            i=r['id'];entry=records.setdefault(i,{'window':r['window'],'subset':r['subset'],'english_id':i,'english_timestamp':r['timestamp'],'arabic_compatible_timestamp':r['converted_timestamp'],'english':r['english'],'original_arabic':'\n'.join(f'{a} {aa[a].timestamp}: {aa[a].clean}' for a in r['arabic_ids'])})
            entry[model+' C draft']=r['draft'];entry[model+' C/D']=r['text'];entry[model+' C basis']=r['basis'];entry[model+' E']='\n'.join(f'{a}: {emap[a]["text"]}' for a in r['arabic_ids'] if a in emap)
    if records:
        fields=list(next(iter(records.values())))
        with (OUT/'all-comparisons.csv').open('w',encoding='utf-8-sig',newline='') as f:
            writer=csv.DictWriter(f,fieldnames=fields);writer.writeheader();writer.writerows(records[i] for i in sorted(records))
    lab.dump(OUT/'strategy-summary.json',summaries)
    diagnostic_summary={}
    for model in lab.MODELS[1:3]:
        d=lab.read(OUT/(lab.tag(model)+'-diagnostic.json'),{});drafts=lab.read(OUT/(lab.tag(model)+'-drafts.json'),{})
        ids=[key.split('/')[0] for key in d if key.endswith('/no-arabic')]
        diagnostic_summary[model]={'baseline_valid_on_diagnostic_targets':sum(drafts.get(i,{}).get('text') is not None for i in ids),'no_arabic_targets':len(ids),'no_arabic_valid':sum(d[i+'/no-arabic'] is not None for i in ids),'reasoned_targets':sum(k.endswith('/reasoned') for k in d),'reasoned_valid':sum(v is not None for k,v in d.items() if k.endswith('/reasoned'))}
    contexts=lab.read(OUT/'translategemma-context.json',{});probe=lab.read(OUT/(lab.tag(lab.MODELS[3])+'-context-probe-drafts.json'),{})
    diagnostic_summary['translategemma_native_context']={'windows':len(contexts),'valid_windows':[k for k,v in contexts.items() if v is not None],'invalid_windows':[k for k,v in contexts.items() if v is None]}
    diagnostic_summary['aya_context_probe']={'attempted_cues':len(probe),'valid_cues':sum(v['text'] is not None for v in probe.values())}
    aya_system=lab.read(OUT/'aya-system-context-diagnostic.json',{})
    diagnostic_summary['aya_system_context']={'attempted_cues':len(aya_system),'valid_cues':sum(v is not None for v in aya_system.values())}
    lab.dump(OUT/'diagnostic-summary.json',diagnostic_summary)
    notes=lab.read(OUT/'case-notes.json',[])
    if notes and models:
        lines=['# Stage 00.01 — Owner dialogue review','', 'These are actual source passages and measured model drafts. C and D have the same dialogue. C uses English timestamps and D uses the converted Arabic-compatible timestamps. E uses original Arabic IDs and timestamps. Blank or rejected translations remain explicitly marked. The observations are provisional bilingual review, pending owner acceptance.','']
        c_by_model={m:{r['id']:r for r in lab.read(OUT/(lab.tag(m)+'-C-D.json'),[])} for m in models}
        e_by_model={m:{r['id']:r for r in lab.read(OUT/(lab.tag(m)+'-E.json'),[])} for m in models}
        for n,case in enumerate(notes,1):
            ids=case['english_ids'];ref=c_by_model[models[0]];arids=sorted({i for j in ids for i in ref[j]['arabic_ids']})
            lines += [f'## {n}. {case["title"]}','',f'**Sample** — {ref[ids[0]]["subset"]}. English cue(s) {", ".join(map(str,ids))}; linked Arabic cue(s) {", ".join(map(str,arids)) or "none"}.','', '**English source and timing**','']
            for i in ids:
                r=ref[i];lines.append(f'- EN {i} `{r["timestamp"]}` (D `{r["converted_timestamp"]}`) — '+r['english'].replace('\n',' / '))
            lines += ['','**Existing Arabic**','']
            for i in arids:lines.append(f'- AR {i} `{aa[i].timestamp}` — '+aa[i].clean.replace('\n',' / '))
            if not arids:lines.append('- No corresponding Arabic cue.')
            for m in models:
                lines+=['',f'**{m}**','']
                for i in ids:
                    r=c_by_model[m][i];draft=(r['draft'] or '[Rejected/missing draft]').replace('\n',' / ');chosen=(r['text'] or '[Rejected/missing selected text]').replace('\n',' / ')
                    lines.append(f'- EN {i} draft — {draft}'+(f' | C/D selected — {chosen}' if draft!=chosen else ''))
                for i in arids:
                    r=e_by_model[m][i];lines.append(f'- E AR {i} ({r["basis"]}) — '+r['text'].replace('\n',' / '))
            lines+=['',f'**Provisional observation** — {case["observation"]}','']
        (OUT/'owner-review.md').write_text('\n'.join(lines),encoding='utf8')
    print(json.dumps({'metrics':perf,'strategy_summary':summaries},ensure_ascii=False,indent=2))


if __name__=='__main__':main()
