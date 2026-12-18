"""Summarize measured Stage 00 call logs without estimating semantic quality."""
import collections
import csv
import json
import statistics
from pathlib import Path
from stage00 import seconds

OUT = Path(__file__).resolve().parent / 'output'


def summarize(path):
    records = [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]
    if not records:
        return None
    grouped = collections.defaultdict(list)
    for record in records:
        grouped[record['label'].split('/')[-1]].append(record)
    results = {}
    for step, rows in grouped.items():
        by_label = collections.defaultdict(list)
        for row in rows:
            by_label[row['label']].append(row)
        successful = [r for r in rows if r['error'] is None]
        sampled = [r['memory_peak'] for r in rows if r['memory_peak']]
        placed = [r['placement'] for r in rows if r['placement'] and r['placement'].get('size')]
        speeds = [r['tokens_per_second'] for r in rows if r['tokens_per_second'] is not None]
        seconds = sum(r['wall_seconds'] for r in rows)
        target_cues = sum(len(group[0]['cue_ids']) for group in by_label.values())
        warm_groups = [group for group in by_label.values() if all((r['metrics'].get('load_duration') or 0) < 2e9 for r in group)]
        warm_seconds = sum(r['wall_seconds'] for group in warm_groups for r in group)
        warm_cues = sum(len(group[0]['cue_ids']) for group in warm_groups)
        cold_overhead = max(0, seconds - warm_seconds - (target_cues-warm_cues)*warm_seconds/warm_cues) if warm_cues else None
        results[step] = {'attempts':len(rows), 'first_attempts':len(by_label),'successful_attempts':len(successful), 'successful_windows':sum(any(r['error'] is None for r in group) for group in by_label.values()),'retries':sum(r['attempt']>1 for r in rows), 'target_cues': target_cues,'invalid_attempts':len(rows)-len(successful),'total_wall_seconds':round(seconds,2),'median_tokens_per_second':round(statistics.median(speeds),2) if speeds else None,'sampled_peak_gpu_mib':max((m['gpu_mib'] for m in sampled),default=None),'sampled_peak_system_ram_mib':max((m['system_ram_used_mib'] for m in sampled),default=None),'max_gpu_util_pct':max((m['gpu_util_pct'] for m in sampled),default=None),'min_model_gpu_placement_pct':round(min(p['size_vram']/p['size']*100 for p in placed),2) if placed else None,'estimated_744_cue_seconds':round(warm_seconds/warm_cues*744+cold_overhead,1) if warm_cues else None,'estimated_one_time_cold_overhead_seconds':round(cold_overhead,1) if cold_overhead is not None else None}
    return {'model':records[0]['model'],'log':path.name,'steps':results}


def main():
    summaries = [summarize(p) for p in sorted(OUT.glob('*-calls.jsonl'))]
    summaries = [s for s in summaries if s]
    (OUT/'metrics-summary.json').write_text(json.dumps(summaries,indent=2),encoding='utf-8')
    for s in summaries:
        print(s['model'],s['log'])
        for step, stats in s['steps'].items():
            print(step, stats)
    comparisons = {p.name.removesuffix('-comparison.json'):json.loads(p.read_text(encoding='utf-8')) for p in sorted(OUT.glob('*-comparison.json'))}
    if comparisons:
        rows = {}
        readability = {}
        for model, data in comparisons.items():
            readability[model] = {}
            variants = tuple(k for k in ('A','A_review','B_draft','B','guarded','focused') if k in data[0])
            for variant in ('original_arabic', *variants):
                values = [(r[variant], seconds(r['timestamp'].split(' --> ')[1])-seconds(r['timestamp'].split(' --> ')[0])) for r in data if r.get(variant) is not None]
                if values:
                    readability[model][variant] = {'valid_cues':len(values), 'max_line_chars':max(len(line) for value,_ in values for line in value.splitlines()), 'above_42_chars':sum(any(len(line)>42 for line in value.splitlines()) for value,_ in values), 'above_20_chars_per_second':sum(len(value.replace('\n',' '))/duration>20 for value,duration in values)}
            for r in data:
                shared = {k:r[k] for k in ('window','arabic_id','timestamp','alignment','english','original_arabic')}
                row = rows.setdefault(r['arabic_id'],shared)
                row.update({f'{model} / {k}':r[k] for k in variants})
        fields = ['window','arabic_id','timestamp','alignment','english','original_arabic'] + [f'{model} / {k}' for model, data in comparisons.items() if data for k in ('A','A_review','B_draft','B','guarded','focused') if k in data[0]]
        with (OUT/'all-model-comparison.csv').open('w',encoding='utf-8-sig',newline='') as f:
            writer = csv.DictWriter(f,fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows[k] for k in sorted(rows))
        (OUT/'readability-summary.json').write_text(json.dumps(readability, indent=2),encoding='utf-8')


if __name__ == '__main__':
    main()
