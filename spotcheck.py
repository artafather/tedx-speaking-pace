"""Independent spot-check: re-download the chosen English track as WebVTT and compare word counts / timings
with what tedx_pace.py derived from json3."""
import csv, json, random, re, sys, os, time
import yt_dlp, tedx_pace as t
talks_csv, n = sys.argv[1], int(sys.argv[2])
rows = list(csv.DictReader(open(talks_csv)))
random.seed(42)
man = [r for r in rows if r['sub_kind'] == 'manual']; aut = [r for r in rows if r['sub_kind'] == 'auto']
pick = random.sample(man, n // 2) + random.sample(aut, n - n // 2)
y = yt_dlp.YoutubeDL({'quiet': True, 'no_warnings': True, 'skip_download': True, 'js_runtimes': {'node': {}}})
TS = re.compile(r'(\d+):(\d\d):(\d\d)\.(\d{3}) --> ')
out = []
for r in pick:
    vid, kind = r['id'], r['sub_kind']
    info = y.extract_info('https://www.youtube.com/watch?v=' + vid, download=False, process=False)
    src, lang = ('subtitles', r['manual_track']) if kind == 'manual' else ('automatic_captions', r['auto_track'])
    f = next(f for f in info[src][lang] if f['ext'] == 'vtt')
    vtt = y.urlopen(f['url']).read().decode('utf-8', 'replace')
    words, times = 0, []
    if kind == 'manual':
        for block in vtt.split('\n\n'):
            m = TS.search(block)
            if not m: continue
            text = block[block.index('\n', m.start()) + 1:] if '\n' in block[m.start():] else ''
            ws = t.word_list(text); words += len(ws)
            if ws: times.append(int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3]) + int(m[4]) / 1000)
    else:
        for block in vtt.split('\n\n'):
            m = TS.search(block)
            if not m: continue
            start = int(m[1]) * 3600 + int(m[2]) * 60 + int(m[3]) + int(m[4]) / 1000
            for line in block.split('\n')[1:]:
                if '<c>' in line:      # only the newly-typed line carries word timing tags
                    first = re.split(r'<\d', line)[0]
                    fw = t.word_list(first); words += len(fw); times += [start] * len(fw)
                    for ts, w in re.findall(r'<(\d+:\d\d:\d\d\.\d{3})><c>([^<]*)</c>', line):
                        ww = t.word_list(w)
                        if ww:
                            h, mi, s = ts.split(':'); times += [int(h) * 3600 + int(mi) * 60 + float(s)] * len(ww); words += len(ww)
                elif line.strip() and not TS.search(line) and False:
                    pass
            # cues without <c> tags are repeats of earlier lines (rolling display) -> ignored
    d = json.load(open(f'data/subs/{vid}.{kind}.json3'))
    segs, jw = t.talk_words(kind, d)
    jt = [s[0] for s in segs]
    res = dict(id=vid, kind=kind, title=r['title'][:45], json3_words=len(jw), vtt_words=words,
               diff_pct=round(100 * (len(jw) - words) / max(words, 1), 2),
               json3_first=round(min(jt), 2), vtt_first=round(min(times), 2) if times else None,
               json3_last=round(max(jt), 2), vtt_last=round(max(times), 2) if times else None,
               wpm=round(float(r['mean_wpm_15']), 1), en_ratio=r['en_ratio'])
    print(res, flush=True); out.append(res)
    time.sleep(2)
json.dump(out, open(sys.argv[3], 'w'), indent=1)
