"""Independent re-implementation of the per-bin computation for a few bins; compares with a bins CSV."""
import csv, json, statistics, re, sys
talks = list(csv.DictReader(open(sys.argv[1])))
bins = {int(r['bin_start_s']): r for r in csv.DictReader(open(sys.argv[2]))}
STR = re.compile(r'[♪♫♬][^♪♫♬\n]*[♪♫♬]|\[[^\]]*\]|\([^)]*\)|<[^>]*>|\{[^}]*\}|[♪♫♬]')
CR = re.compile(r'^\s*(Transcriber|Reviewer|Translator|Translated by|Transcribed by|Subtitles? by|Captions? by|Reviewed by|Proofreader|Corrector)\b', re.I)
def words(txt):
    txt = '\n'.join(l for l in txt.split('\n') if not CR.match(l))
    return [w for w in STR.sub(' ', txt.replace('>>', ' ').replace('&nbsp;', ' ')).split() if any(c.isalnum() or c == '_' for c in w)]
def items(r):
    d = json.load(open(f"data/subs/{r['id']}.{r['sub_kind']}.json3")); out = []
    if r['sub_kind'] == 'manual':
        for ev in d['events']:
            if 'segs' in ev:
                n = len(words(''.join(s.get('utf8', '') for s in ev['segs']))); a = ev['tStartMs'] / 1000; b = a + ev.get('dDurationMs', 0) / 1000
                if n and b > a: out.append(('s', a, b, n))
    else:
        evs = [e for e in d['events'] if 'segs' in e and not e.get('aAppend')]
        for i, ev in enumerate(evs):
            timed = len(ev['segs']) > 1 or 'tOffsetMs' in ev['segs'][0]
            if timed:
                for s in ev['segs']:
                    out += [('p', (ev['tStartMs'] + s.get('tOffsetMs', 0)) / 1000)] * len(words(s.get('utf8', '')))
            else:
                ws = words(ev['segs'][0].get('utf8', ''))
                if len(ws) == 1: out.append(('p', ev['tStartMs'] / 1000))
                elif ws:
                    end = ev['tStartMs'] + ev.get('dDurationMs', 0)
                    if i + 1 < len(evs): end = min(end, evs[i + 1]['tStartMs'])
                    out += [('p', (ev['tStartMs'] + (end - ev['tStartMs']) * (k + .5) / len(ws)) / 1000) for k in range(len(ws))]
    return out
cache = {r['id']: items(r) for r in talks}
worst = 0
for b0 in [int(x) for x in sys.argv[3].split(',')]:
    vals = []
    for r in talks:
        if float(r['duration']) < b0 + 10: continue
        c = 0
        for it in cache[r['id']]:
            if it[0] == 's':
                ov = min(it[2], b0 + 10) - max(it[1], b0)
                if ov > 0: c += it[3] * ov / (it[2] - it[1])
            elif b0 <= it[1] < b0 + 10: c += 1
        vals.append(c * 6)
    ref = bins[b0]
    m, s = statistics.mean(vals), (statistics.stdev(vals) if len(vals) > 1 else float('nan'))
    worst = max(worst, abs(m - float(ref['mean_wpm'])))
    print(f"bin {b0:5d}s  N indep={len(vals)} csv={ref['n_talks']}  mean indep={m:.3f} csv={ref['mean_wpm']}  std indep={s:.3f} csv={ref['std_wpm']}")
print('max |mean diff| =', round(worst, 4))
