#!/usr/bin/env python3
"""
tedx_pace.py (v2) - speaking pace (words per minute in 10 s bins) of the top-N most-viewed
TEDx Talks on the official @TEDx YouTube channel, uploaded before a cutoff date.

Stages (all cached / resumable under --data):
  1. list   : channel "Popular" sort via YouTube's InnerTube browse paging -> data/listing.json
  2. fetch  : yt-dlp metadata (exact views, upload_date, duration, caption tracks) + English caption
              tracks as json3 (manual and original-language auto ASR); de-duplicated SRT written
              from them. ThreadPoolExecutor, per-worker jittered sleep, backoff, global cool-down
              on repeated bot checks. Per-video result -> data/meta/<id>.json (atomic writes).
              Transient failures are NOT cached; they are retried and reported as 'failed'.
  3. select : scan the popularity list until N qualified talks are found AND no unscanned talk
              could out-rank the N-th by exact view count (listing counts are rounded), then
              take the top N by exact view count.
  4. parse  : json3 -> words; auto ASR uses word-level timestamps (points), manual cues are spread
              proportionally over the cue time. ProcessPoolExecutor.
  5. stats  : per bin mean / sample std / SEM / 95% CI over talks whose video duration covers
              the whole bin -> bins*.csv ; plots -> tedx_pace*.png

Example:  python tedx_pace.py --top 1000 --workers 6 --max-min 15,30
          python tedx_pace.py --top 10000 --workers 6 --max-min 15,30 --tag _top10k
"""
import argparse, concurrent.futures as cf, csv, json, math, os, random, re, sys, threading, time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
UA = ('Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) '
      'Chrome/130.0 Safari/537.36')
HDR = {'User-Agent': UA, 'Accept-Language': 'en-US,en;q=0.9', 'Cookie': 'CONSENT=YES+1; SOCS=CAI'}
BIN_S = 10
META_VERSION = 2
MIN_N_PLOT = 30

def log(*a):
    print(time.strftime('%H:%M:%S'), *a, file=sys.stderr, flush=True)

def atomic_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f'{path}.tmp.{os.getpid()}.{threading.get_ident()}'
    with open(tmp, 'w') as f:
        json.dump(obj, f)
    os.replace(tmp, path)

def atomic_text(path, text):
    tmp = f'{path}.tmp.{os.getpid()}.{threading.get_ident()}'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(text)
    os.replace(tmp, path)

# ============================================================================ 1. listing
def _find(o, key):
    if isinstance(o, dict):
        for k, v in o.items():
            if k == key:
                yield v
            yield from _find(v, key)
    elif isinstance(o, list):
        for x in o:
            yield from _find(x, key)

def _http(url, data=None, tries=8):
    h = dict(HDR)
    if data is not None:
        h['Content-Type'] = 'application/json'
        data = json.dumps(data).encode()
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=h), timeout=30) as r:
                return r.read().decode()
        except Exception as e:
            wait = min(120, 2 ** i + random.random())
            log(f'listing http error {e!r}; retry in {wait:.0f}s')
            time.sleep(wait)
    raise RuntimeError('listing request failed')

def parse_views(txt):
    m = re.match(r'([\d.,]+)\s*([KMB]?)\s*views?', txt or '')
    if not m:
        return None
    return int(round(float(m.group(1).replace(',', '')) * {'': 1, 'K': 1e3, 'M': 1e6, 'B': 1e9}[m.group(2)]))

def views_upper_bound(text):
    """Largest exact view count that YouTube could display as `text` (it truncates, e.g. 5.4M = 5.40-5.49M)."""
    m = re.match(r'([\d.,]+)\s*([KMB]?)', text or '')
    if not m:
        return float('inf')
    num = m.group(1).replace(',', '')
    unit = {'': 1, 'K': 1e3, 'M': 1e6, 'B': 1e9}[m.group(2)]
    dec = len(num.split('.')[1]) if '.' in num else 0
    step = unit / (10 ** dec) if unit > 1 else 1
    return float(num) * unit + step

def _entries_from(resp):
    out = []
    for lv in _find(resp, 'lockupViewModel'):
        if lv.get('contentType') != 'LOCKUP_CONTENT_TYPE_VIDEO':
            continue
        md = lv.get('metadata', {})
        title = next(_find(md, 'title'), {}).get('content', '')
        parts = [p['text']['content'] for pl in _find(md, 'metadataParts') for p in pl if 'text' in p]
        vtxt = next((p for p in parts if 'view' in p), None)
        age = next((p for p in parts if 'ago' in p), None)
        badge = next((b['text'] for b in _find(lv, 'thumbnailBadgeViewModel') if re.fullmatch(r'[\d:]+', b.get('text', ''))), None)
        out.append({'id': lv['contentId'], 'title': title, 'views_text': vtxt, 'views_approx': parse_views(vtxt),
                    'age_text': age, 'badge': badge})
    return out

def _next_token(resp):
    for c in _find(resp, 'continuationItemRenderer'):
        t = next(_find(c, 'token'), None)
        if t:
            return t
    return None

def ensure_listing(data_dir, need, channel='@TEDx'):
    """Ensure data/listing.json holds >= need entries of the channel's Popular sort (or the channel is exhausted)."""
    path = os.path.join(data_dir, 'listing.json')
    st = json.load(open(path)) if os.path.exists(path) else {'entries': [], 'token': None, 'done': False}
    st.setdefault('dups', 0)
    if len(st['entries']) >= need or st['done']:
        return st['entries']
    ctx = {'client': {'clientName': 'WEB', 'clientVersion': '2.20261206.00.00', 'hl': 'en', 'gl': 'US'}}
    api = 'https://www.youtube.com/youtubei/v1/browse?prettyPrint=false'
    tok = st['token']
    if tok is None:
        html = _http(f'https://www.youtube.com/{channel}/videos')
        d = json.loads(re.search(r'ytInitialData\s*=\s*(\{.*?\});</script>', html).group(1))
        for c in _find(d, 'chipViewModel'):
            if c.get('text') == 'Popular':
                tok = c['tapCommand']['innertubeCommand']['continuationCommand']['token']
        if not tok:
            raise RuntimeError('could not find the Popular sort chip on the channel page')
    seen = set(e['id'] for e in st['entries'])
    pages = 0
    while len(st['entries']) < need and tok:
        resp = json.loads(_http(api, {'context': ctx, 'continuation': tok}))
        for e in _entries_from(resp):
            if e['id'] in seen:
                st['dups'] += 1
                continue
            seen.add(e['id']); st['entries'].append(e)
        tok = _next_token(resp)
        st['token'] = tok
        pages += 1
        if pages % 20 == 0:
            log(f'listing: {len(st["entries"])} entries')
            atomic_json(path, st)
        time.sleep(0.3)
    st['done'] = tok is None
    atomic_json(path, st)
    log(f'listing: {len(st["entries"])} entries cached (exhausted={st["done"]}, duplicates dropped={st["dups"]})')
    return st['entries']

# ============================================================================ 2. fetch
_cool_until = 0.0
_cool_lock = threading.Lock()
_tls = threading.local()
_pace_lock = threading.Lock()
_next_slot = 0.0
_gap = 0.0

def _pace():
    """Global request spacing shared by all workers (seconds between request starts = _gap)."""
    global _next_slot
    with _pace_lock:
        now = time.time()
        start = max(now, _next_slot)
        _next_slot = start + _gap
    if start > now:
        time.sleep(start - now)

CLIENT_ROTATION = [None, ['web_embedded'], ['tv_embedded'], ['android_vr'], ['mweb']]
_stats_lock = threading.Lock()
FETCH_STATS = {'bot_checks': 0, 'other_errors': 0, 'permanent': 0}
BOT_PAT = re.compile(r'429|Too Many Requests|not a bot|rate.?limit|HTTP Error 403|Please try again later', re.I)
PERMANENT_PAT = re.compile(r'Video unavailable|Private video|members-only|This video is not available|has been removed|'
                           r'terminated|confirm your age|age-restricted|inappropriate for some users|copyright', re.I)

def _bump(k):
    with _stats_lock:
        FETCH_STATS[k] += 1

def _cooldown(seconds):
    global _cool_until
    with _cool_lock:
        _cool_until = max(_cool_until, time.time() + seconds)

def _wait_cooldown():
    while True:
        w = _cool_until - time.time()
        if w <= 0:
            return
        time.sleep(min(w, 5) + random.random())

def _has_json3(fmts):
    return any(f.get('ext') == 'json3' for f in (fmts or []))

def en_tracks(info):
    """English caption tracks to fetch: manual (en, en-US, en-GB, ...) and original-language auto ASR.
    Auto-translated tracks (e.g. 'en-fr', or 'en' when the original is another language) are never used.
    Tracks without a json3 rendition (e.g. HLS-manifest copies of uploaded subs listed under automatic
    captions on old videos) are not real ASR and are ignored."""
    subs = info.get('subtitles') or {}
    manual = sorted(k for k in subs if re.fullmatch(r'en(-[A-Za-z]{2,4})?', k) and _has_json3(subs[k]))
    man = ('en' if 'en' in manual else (manual[0] if manual else None))
    auto = info.get('automatic_captions') or {}
    origs = [k for k in auto if k.endswith('-orig')]
    if 'en-orig' in auto and _has_json3(auto['en-orig']):
        a = 'en-orig'
    elif 'en' in auto and not origs and _has_json3(auto['en']):
        a = 'en'                     # plain 'en' ASR track with no *-orig marker
    else:
        a = None
    return man, a, origs

def audio_language(info, origs):
    if origs:
        return origs[0][:-5]
    return info.get('language')

def _get_json3(y, info, src, lang):
    fmts = (info.get(src) or {}).get(lang) or []
    f = next((f for f in fmts if f.get('ext') == 'json3'), None)
    if f is None:
        raise RuntimeError(f'no json3 format for {src}/{lang}')
    with y.urlopen(f['url']) as r:
        data = r.read()
    d = json.loads(data)
    if 'events' not in d:
        raise RuntimeError('json3 without events')
    return d

def fetch_one(vid, data_dir, cutoff, args, entry):
    """Returns a meta dict. Cached (permanent) outcomes are written to data/meta/<id>.json."""
    import yt_dlp
    meta_path = os.path.join(data_dir, 'meta', vid + '.json')
    if os.path.exists(meta_path):
        m = json.load(open(meta_path))
        if m.get('v') == META_VERSION:
            return m
    subs_dir = os.path.join(data_dir, 'subs')
    os.makedirs(subs_dir, exist_ok=True)
    url = f'https://www.youtube.com/watch?v={vid}'
    base = {'v': META_VERSION, 'id': vid, 'title': entry.get('title', '')}
    last_err = ''
    for attempt in range(args.retries):
        _wait_cooldown()
        _pace()
        time.sleep(args.sleep * (0.5 + random.random()))
        try:
            if getattr(_tls, 'y', None) is None:
                opts = {'quiet': True, 'no_warnings': True, 'skip_download': True, 'socket_timeout': 30,
                        'js_runtimes': {'node': {}}, 'noprogress': True, 'retries': 2}
                clients = CLIENT_ROTATION[getattr(_tls, 'rot', 0) % len(CLIENT_ROTATION)] if args.player_clients == 'rotate' \
                    else (args.player_clients.split(',') if args.player_clients else None)
                if clients:
                    opts['extractor_args'] = {'youtube': {'player_client': clients}}
                _tls.y = yt_dlp.YoutubeDL(opts)
            y = _tls.y
            info = y.extract_info(url, download=False, process=False)
            man, auto, origs = en_tracks(info)
            m = dict(base, title=info.get('title') or base['title'], upload_date=info.get('upload_date'),
                     duration=info.get('duration'), views=info.get('view_count'), live_status=info.get('live_status'),
                     language=info.get('language'), orig_tracks=origs, manual_track=man, auto_track=auto)
            alang = audio_language(info, origs)
            if not info.get('upload_date'):
                raise RuntimeError('missing upload_date')
            if info['upload_date'] >= cutoff:
                m['status'] = 'excluded_after_cutoff'
            elif info.get('live_status') in ('is_live', 'is_upcoming', 'post_live'):
                m['status'] = 'excluded_live'
            elif (info.get('duration') or 0) < 60:
                m['status'] = 'excluded_short'
            elif alang and not str(alang).lower().startswith('en'):
                m['status'] = 'excluded_non_english_audio'; m['audio_lang'] = alang
            elif not man and not auto:
                m['status'] = 'no_en_subs'
            else:
                for kind, src, lang in (('manual', 'subtitles', man), ('auto', 'automatic_captions', auto)):
                    if lang:
                        d = _get_json3(y, info, src, lang)
                        atomic_json(os.path.join(subs_dir, f'{vid}.{kind}.json3'), d)
                m['status'] = 'fetched'          # final classification happens in the parse stage
            atomic_json(meta_path, m)
            return m
        except Exception as e:
            last_err = str(e)[:300]
            if BOT_PAT.search(last_err):
                _bump('bot_checks')
                _tls.y = None
                _tls.rot = getattr(_tls, 'rot', 0) + 1
                cd = min(900, 10 * 2 ** attempt) * (0.7 + 0.6 * random.random())
                log(f'  bot-check/throttle on {vid} (attempt {attempt+1}/{args.retries}): backoff {cd:.0f}s'
                    + (' [global cool-down]' if attempt >= 2 else ''))
                (_cooldown if attempt >= 2 else time.sleep)(cd)
            elif PERMANENT_PAT.search(last_err):
                _bump('permanent')
                m = dict(base, status='unavailable', error=last_err)
                atomic_json(meta_path, m)
                return m
            else:
                _bump('other_errors')
                log(f'  error on {vid} (attempt {attempt+1}/{args.retries}): {last_err[:160]}')
                time.sleep(min(60, 2 ** attempt * 2 + random.random()))
    log(f'  FAILED {vid} after {args.retries} attempts: {last_err[:160]}')
    return dict(base, status='failed', error=last_err)          # not cached -> retried in a later pass / run

def fetch_batch(entries, data_dir, cutoff, args):
    res = {}
    todo = list(entries)
    for rnd in range(1 + args.retry_passes):
        if not todo:
            break
        if rnd:
            log(f'  retry pass {rnd}: {len(todo)} failed videos')
            time.sleep(30)
        done = 0
        with cf.ThreadPoolExecutor(args.workers) as ex:
            futs = {ex.submit(fetch_one, e['id'], data_dir, cutoff, args, e): e for e in todo}
            for f in cf.as_completed(futs):
                e = futs[f]
                try:
                    res[e['id']] = f.result()
                except Exception as ex_:
                    res[e['id']] = {'id': e['id'], 'status': 'failed', 'error': repr(ex_)}
                done += 1
                if done % 100 == 0:
                    log(f'  fetched {done}/{len(todo)}')
        todo = [e for e in todo if res[e['id']]['status'] == 'failed']
    return res

# ============================================================================ 4. parse
STRIP = [re.compile(r'[♪♫♬][^♪♫♬\n]*[♪♫♬]'), re.compile(r'<[^>]*>'), re.compile(r'\[[^\]]*\]'), re.compile(r'\([^)]*\)'), re.compile(r'[♪♫♬]+'),
         re.compile(r'\{[^}]*\}')]
CREDIT = re.compile(r'^\s*(Transcriber|Reviewer|Translator|Translated by|Transcribed by|Subtitles? by|'
                    r'Captions? by|Reviewed by|Proofreader|Corrector)\b', re.I)
EN_STOP = set('''the a an and or but of to in on at for with from by as is are was were be been being it its this that
these those i you he she we they me him her us them my your his our their not no do does did have has had will would
can could should so if then than there here what which who when where why how all just about into out up down very
''' .split())

def clean_text(s):
    lines = []
    for l in s.split('\n'):
        if CREDIT.match(l):
            continue
        for r in STRIP:
            l = r.sub(' ', l)
        lines.append(l)
    s = ' '.join(lines).replace('&nbsp;', ' ').replace('&amp;', '&').replace('>>', ' ')
    return re.sub(r'\s+', ' ', s).strip()

def word_list(s):
    return [w for w in clean_text(s).split() if re.search(r'\w', w)]

def json3_manual_segments(d):
    """Manual captions -> [(start_s, end_s, n_words, text)]: each cue's words spread over the cue."""
    out = []
    for ev in d.get('events', []):
        if 'segs' not in ev:
            continue
        txt = ''.join(s.get('utf8', '') for s in ev['segs'])
        s = ev.get('tStartMs', 0) / 1000.0
        e = s + ev.get('dDurationMs', 0) / 1000.0
        ws = word_list(txt)
        if ws and e > s:
            out.append((s, e, len(ws), ' '.join(ws)))
    return out

def json3_auto_words(d):
    """Auto ASR captions -> [(t_s, word)] using word-level offsets; append/newline events carry no words,
    so nothing is double counted (the rolling 2-line display only exists in the vtt/srt renderings)."""
    evs = [ev for ev in d.get('events', []) if 'segs' in ev and not ev.get('aAppend')]
    out = []
    for i, ev in enumerate(evs):
        t0 = ev.get('tStartMs', 0)
        segs = ev['segs']
        timed = len(segs) > 1 or 'tOffsetMs' in segs[0]
        if timed:
            for sg in segs:
                for w in word_list(sg.get('utf8', '')):
                    out.append(((t0 + sg.get('tOffsetMs', 0)) / 1000.0, w))
        else:  # no word timing: spread evenly over the event (clipped at the next event start)
            ws = word_list(''.join(sg.get('utf8', '') for sg in segs))
            end = t0 + ev.get('dDurationMs', 0)
            if i + 1 < len(evs):
                end = min(end, evs[i + 1].get('tStartMs', end))
            if len(ws) == 1:        # single-word event = a word at offset 0 (no tOffsetMs needed)
                out.append((t0 / 1000.0, ws[0]))
            else:
                for k, w in enumerate(ws):
                    out.append(((t0 + (end - t0) * (k + 0.5) / len(ws)) / 1000.0, w))
    return out

def bin_spread(segs, nbins, bin_s=BIN_S):
    """Words of each (start, end, n) cue distributed over bins proportionally to time overlap."""
    out = [0.0] * nbins
    lim = nbins * bin_s
    for s, e, n, *_ in segs:
        if e <= s or s >= lim:
            continue
        for b in range(int(s // bin_s), min(nbins, int(math.ceil(e / bin_s)))):
            ov = min(e, (b + 1) * bin_s) - max(s, b * bin_s)
            if ov > 0:
                out[b] += n * ov / (e - s)
    return out

def bin_points(times, nbins, bin_s=BIN_S):
    out = [0.0] * nbins
    for t in times:
        b = int(t // bin_s)
        if 0 <= b < nbins:
            out[b] += 1
    return out

def covered_bins(duration, nbins, bin_s=BIN_S):
    """Number of leading bins that lie completely inside the video: bin b covered iff duration >= (b+1)*bin_s."""
    if not duration or duration <= 0:
        return 0
    return min(nbins, int(math.floor(duration / bin_s + 1e-9)))

def _fmt_ts(t):
    ms = int(round(t * 1000)); h, ms = divmod(ms, 3600000); m, ms = divmod(ms, 60000); s, ms = divmod(ms, 1000)
    return f'{h:02d}:{m:02d}:{s:02d},{ms:03d}'

def srt_from(kind, d):
    cues = []
    if kind == 'manual':
        for ev in d.get('events', []):
            if 'segs' in ev:
                txt = ''.join(s.get('utf8', '') for s in ev['segs']).strip()
                if txt:
                    s = ev.get('tStartMs', 0) / 1000; cues.append((s, s + ev.get('dDurationMs', 0) / 1000, txt))
    else:
        evs = [ev for ev in d.get('events', []) if 'segs' in ev and not ev.get('aAppend')]
        for i, ev in enumerate(evs):
            txt = ''.join(s.get('utf8', '') for s in ev['segs']).strip()
            if not txt:
                continue
            s = ev.get('tStartMs', 0); e = s + ev.get('dDurationMs', 0)
            if i + 1 < len(evs):
                e = min(e, evs[i + 1].get('tStartMs', e))
            cues.append((s / 1000, e / 1000, txt))
    return '\n'.join(f'{i}\n{_fmt_ts(s)} --> {_fmt_ts(e)}\n{t}\n' for i, (s, e, t) in enumerate(cues, 1))

def english_ratio(words):
    if not words:
        return 0.0
    ws = [re.sub(r'[^a-z\']', '', w.lower()) for w in words]
    return sum(1 for w in ws if w in EN_STOP) / len(ws)

def talk_words(kind, d):
    """-> (segments for bin_spread, words list).  Auto words become zero-length point events."""
    if kind == 'manual':
        segs = json3_manual_segments(d)
        return segs, [w for s in segs for w in s[3].split()]
    pts = json3_auto_words(d)
    return pts, [w for _, w in pts]

def bin_talk(kind, segs, nbins):
    return bin_spread(segs, nbins) if kind == 'manual' else bin_points([t for t, _ in segs], nbins)

def parse_talk(job):
    """Classify the track to use and bin it.  Returns a dict (no exceptions escape)."""
    vid, duration, data_dir, nbins, min_words_per_min = job
    r = {'id': vid}
    try:
        tracks = {}
        for kind in ('manual', 'auto'):
            p = os.path.join(data_dir, 'subs', f'{vid}.{kind}.json3')
            if os.path.exists(p):
                d = json.load(open(p))
                segs, words = talk_words(kind, d)
                tracks[kind] = (d, segs, words)
        thresh = 30 + min_words_per_min * duration / 60.0         # (near-)empty / music-only tracks rejected
        chosen = None
        for kind in ('manual', 'auto'):
            if kind in tracks and len(tracks[kind][2]) >= thresh:
                chosen = kind; break
        r['words_manual'] = len(tracks['manual'][2]) if 'manual' in tracks else None
        r['words_auto'] = len(tracks['auto'][2]) if 'auto' in tracks else None
        if chosen is None:
            r['status'] = 'no_usable_en_subs' if tracks else 'no_en_subs'
            return r
        d, segs, words = tracks[chosen]
        r['sub_kind'] = chosen
        r['en_ratio'] = round(english_ratio(words), 3)
        if r['en_ratio'] < 0.15:
            r['status'] = 'excluded_non_english_text'
            return r
        wb = bin_talk(chosen, segs, nbins)
        r['bins'] = wb
        r['covered'] = covered_bins(duration, nbins)
        r['words'] = len(words)
        times = [s[0] for s in segs]
        ends = [s[1] for s in segs] if chosen == 'manual' else times
        r['speech_start_s'] = min(times); r['speech_end_s'] = max(ends)
        r['wpm_whole'] = len(words) / (duration / 60.0)
        span = r['speech_end_s'] - r['speech_start_s']
        r['wpm_speech_span'] = len(words) / (span / 60.0) if span > 0 else float('nan')
        # sensitivity: same talk's pace from the other track (if both exist), whole video
        for k in ('manual', 'auto'):
            if k in tracks:
                r[f'wpm_whole_{k}'] = len(tracks[k][2]) / (duration / 60.0)
        srt = os.path.join(data_dir, 'subs', f'{vid}.en.srt')
        atomic_text(srt, srt_from(chosen, d))
        r['status'] = 'ok'
    except Exception as e:
        r['status'] = 'parse_error'; r['error'] = repr(e)[:300]
    return r

# ============================================================================ 3. select
def select(args, cutoff):
    """Walk the popularity list until N talks qualify and no unscanned talk could beat the N-th by exact views."""
    data = args.data
    scanned = {}       # id -> meta (with rank) ; insertion = rank order
    parsed = {}        # id -> parse result
    idx = 0
    entries = ensure_listing(data, args.top, args.channel)
    pool = cf.ProcessPoolExecutor(args.parse_workers)

    def ok_list():
        return [scanned[i] for i in scanned if scanned[i]['status'] == 'ok']

    while True:
        oks = ok_list()
        if len(oks) >= args.top:
            nth = sorted((m['views'] for m in oks), reverse=True)[args.top - 1]
            entries = ensure_listing(data, idx + 1, args.channel)
            if idx >= len(entries):
                break
            ub = views_upper_bound(entries[idx].get('views_text') or str(entries[idx].get('views_approx')))
            if ub < nth:
                log(f'stop: next listed talk (rank {idx+1}, "{entries[idx].get("views_text")}", <= {ub:,.0f}) '
                    f'cannot beat #{args.top} ({nth:,} views)')
                break
            size = 50
        else:
            size = max(20, int((args.top - len(oks)) * 1.15))
        entries = ensure_listing(data, idx + size, args.channel)
        batch = entries[idx: idx + size]
        if not batch:
            log('listing exhausted'); break
        cached = sum(1 for e in batch if os.path.exists(os.path.join(data, 'meta', e['id'] + '.json')))
        log(f'batch ranks {idx+1}-{idx+len(batch)} ({cached} cached); ok so far {len(oks)}')
        res = fetch_batch(batch, data, cutoff, args)
        jobs = [(e['id'], res[e['id']]['duration'], data, args.nbins, args.min_wpm_track)
                for e in batch if res[e['id']]['status'] == 'fetched']
        for p in pool.map(parse_talk, jobs, chunksize=8):
            parsed[p['id']] = p
        for k, e in enumerate(batch):
            m = dict(res[e['id']]); m['rank'] = idx + k + 1
            m['views_text'] = e.get('views_text'); m['views_approx'] = e.get('views_approx')
            if m['status'] == 'fetched':
                p = parsed[e['id']]
                m['status'] = p['status']
                m.update({k2: v for k2, v in p.items() if k2 not in ('bins', 'status', 'id')})
            scanned[e['id']] = m
        idx += len(batch)
    pool.shutdown()
    oks = sorted(ok_list(), key=lambda m: -m['views'])[:args.top]
    return oks, scanned, parsed

# ============================================================================ 5. stats + plots
def bin_stats(W, nb):
    import numpy as np
    X = W[:, :nb]
    N = (~np.isnan(X)).sum(0)
    with np.errstate(invalid='ignore', divide='ignore'):
        mean = np.nanmean(X, 0)
        std = np.nanstd(X, 0, ddof=1)
        sem = std / np.sqrt(N)
    return N, mean, std, sem

def plot(path, nb, N, mean, err, n, nm, before, err_label, title_extra='', name=None):
    import matplotlib; matplotlib.use('Agg')
    import matplotlib.pyplot as plt, numpy as np
    starts = np.arange(nb) * BIN_S / 60.0
    width = BIN_S / 60.0
    low = N < MIN_N_PLOT
    fig, ax = plt.subplots(figsize=(18 if nb <= 90 else 24, 7), dpi=150)
    col = np.where(low, '#bbbbbb', '#e62b1e')
    ax.bar(starts, np.nan_to_num(mean), width=width * 0.88, align='edge', color=col, edgecolor='none', alpha=0.9,
           label=f'mean WPM per 10 s bin ({err_label} error bars)')
    ax.errorbar(starts + width * 0.44, mean, yerr=err, fmt='none', ecolor='#333333', elinewidth=0.7, capsize=1.2, alpha=0.7)
    if low.any():
        from matplotlib.patches import Patch
        ax.add_artist(ax.legend(handles=[Patch(color='#bbbbbb', label=f'grey bars: N < {MIN_N_PLOT} talks (unreliable)')],
                                loc='upper right', framealpha=0.9))
    total_min = nb * BIN_S / 60
    ax.set_xlim(0, total_min)
    step = 1 if total_min <= 15 else 2
    ax.set_xticks(np.arange(0, total_min + 0.01, step))
    ax.set_xticks(np.arange(0, total_min + 0.01, 1 if step == 2 else 1 / 6), minor=True)
    ax.set_xlabel('Time into video (minutes); each bar = one 10-second bin, starting at its left edge')
    ax.set_ylabel('Speaking pace (words per minute)')
    ax.set_ylim(0, max(np.nanmax(mean + np.nan_to_num(err)) * 1.08, 10))
    ax.grid(axis='y', alpha=0.3)
    ax2 = ax.twinx()
    ax2.step(np.append(starts, total_min), np.append(N, N[-1]), where='post', color='#1f77b4', alpha=0.45, lw=1.5,
             label='N talks in bin (right axis)')
    ax2.axhline(MIN_N_PLOT, color='#1f77b4', ls=':', lw=0.8, alpha=0.5)
    ax2.set_ylabel('N talks contributing to bin', color='#1f77b4'); ax2.set_ylim(0, max(N) * 1.08)
    ax2.tick_params(axis='y', colors='#1f77b4')
    h1, l1 = ax.get_legend_handles_labels(); h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, loc='upper center', bbox_to_anchor=(0.5, -0.09), ncol=2, framealpha=0.9)
    ax.set_title(f'Speaking pace over the first {total_min:g} min of ' + (name or f'the {n:,} most-viewed TEDx Talks') + f' uploaded before {before} '
                 f'({nm:,} manual / {n-nm:,} auto English captions){title_extra}\n'
                 'Source: YouTube "TEDx Talks" channel (@TEDx) captions; a talk counts in a bin only if the video covers the whole bin',
                 fontsize=12)
    tmp = os.path.join(os.path.dirname(path), '.' + os.path.basename(path) + '.tmp.png')
    fs = 12 if len(fig._suptitle.get_text() if fig._suptitle else ax.get_title()) < 150 else 10.5
    ax.title.set_fontsize(fs)
    fig.tight_layout(); fig.savefig(tmp); plt.close(fig); os.replace(tmp, path)

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--top', type=int, default=1000, help='number of talks (most viewed, qualifying) to use')
    ap.add_argument('--workers', type=int, default=6, help='concurrent download threads')
    ap.add_argument('--parse-workers', type=int, default=os.cpu_count())
    ap.add_argument('--max-min', default='15,30', help='comma list of plot windows in minutes (15 -> no suffix, others -> _<m>min)')
    ap.add_argument('--before', default='2025-01-01', help='only videos uploaded before this date')
    ap.add_argument('--gap', type=float, default=0.0, help='minimum seconds between request starts across ALL workers (global pacing)')
    ap.add_argument('--sleep', type=float, default=1.5, help='mean jittered sleep per request per worker (s)')
    ap.add_argument('--retries', type=int, default=6)
    ap.add_argument('--retry-passes', type=int, default=2, help='extra passes over failed videos per batch')
    ap.add_argument('--min-wpm-track', type=float, default=20, help='reject tracks with < 30 + this*minutes words')
    ap.add_argument('--player-clients', default='')
    ap.add_argument('--data', default=os.path.join(HERE, 'data'))
    ap.add_argument('--out', default=HERE)
    ap.add_argument('--tag', default='', help='suffix for outputs, e.g. _top10k')
    ap.add_argument('--channel', default='@TEDx')
    a = ap.parse_args()
    windows = sorted(int(x) for x in a.max_min.split(','))
    a.nbins = max(windows) * 60 // BIN_S
    global _gap
    _gap = a.gap
    cutoff = a.before.replace('-', '')
    t0 = time.time()
    oks, scanned, parsed = select(a, cutoff)
    t_sel = time.time() - t0
    import numpy as np
    from collections import Counter
    st = Counter(m['status'] for m in scanned.values())
    W = np.full((len(oks), a.nbins), np.nan)
    for i, m in enumerate(oks):
        p = parsed[m['id']]
        c = p['covered']
        W[i, :c] = np.array(p['bins'][:c]) * 60.0 / BIN_S
        n15 = min(c, 90)
        m['mean_wpm_15'] = float(np.mean(W[i, :n15])) if n15 else float('nan')
        m['mean_wpm_covered'] = float(np.mean(W[i, :c])) if c else float('nan')
    nm = sum(1 for m in oks if m['sub_kind'] == 'manual')
    tag = a.tag
    np.save(os.path.join(a.out, f'wpm_matrix{tag}.npy'), W)
    cols = ['rank', 'id', 'title', 'views', 'views_text', 'duration', 'upload_date', 'sub_kind', 'manual_track', 'auto_track',
            'words', 'words_manual', 'words_auto', 'en_ratio', 'speech_start_s', 'speech_end_s', 'wpm_whole',
            'wpm_speech_span', 'mean_wpm_15', 'mean_wpm_covered', 'wpm_whole_manual', 'wpm_whole_auto']
    with open(os.path.join(a.out, f'talks{tag}.csv'), 'w', newline='') as f:
        w = csv.DictWriter(f, cols, extrasaction='ignore'); w.writeheader()
        for m in oks:
            w.writerow(m)
    with open(os.path.join(a.out, f'scanned{tag}.csv'), 'w', newline='') as f:
        c2 = ['rank', 'id', 'title', 'status', 'views', 'views_text', 'upload_date', 'duration', 'language', 'orig_tracks',
              'manual_track', 'auto_track', 'audio_lang', 'words_manual', 'words_auto', 'en_ratio', 'error']
        w = csv.DictWriter(f, c2, extrasaction='ignore'); w.writeheader()
        for m in scanned.values():
            w.writerow(m)
    out_files = []
    for win in windows:
        nb = win * 60 // BIN_S
        N, mean, std, sem = bin_stats(W, nb)
        suf = tag + ('' if win == 15 else f'_{win}min')
        bp = os.path.join(a.out, f'bins{suf}.csv')
        with open(bp, 'w', newline='') as f:
            w = csv.writer(f)
            w.writerow(['bin_start_s', 'bin_end_s', 'n_talks', 'mean_wpm', 'std_wpm', 'sem_wpm', 'ci95_low', 'ci95_high'])
            for b in range(nb):
                ci = 1.96 * sem[b]
                w.writerow([b * BIN_S, (b + 1) * BIN_S, int(N[b])] +
                           [('' if np.isnan(v) else round(float(v), 3)) for v in (mean[b], std[b], sem[b], mean[b] - ci, mean[b] + ci)])
        p1 = os.path.join(a.out, f'tedx_pace{suf}.png')
        plot(p1, nb, N, mean, std, len(oks), nm, a.before, '±1 SD across talks')
        p2 = os.path.join(a.out, f'tedx_pace{suf}_ci95.png')
        plot(p2, nb, N, mean, 1.96 * sem, len(oks), nm, a.before, '95% CI of the mean', ' — 95% CI')
        out_files += [bp, p1, p2]
    per_talk = np.array([m['mean_wpm_15'] for m in oks])
    both = [m for m in oks if m.get('wpm_whole_manual') is not None and m.get('wpm_whole_auto') is not None]
    summary = {
        'talks_used': len(oks), 'manual_subs': nm, 'auto_subs': len(oks) - nm,
        'scanned_candidates': len(scanned), 'status_counts': dict(st),
        'rank_range_scanned': [1, len(scanned)],
        'views_of_last_included': int(oks[-1]['views']) if oks else None,
        'mean_of_per_talk_mean_wpm_first15min': float(np.nanmean(per_talk)),
        'sd_of_per_talk_mean_wpm_first15min': float(np.nanstd(per_talk, ddof=1)),
        'median_per_talk_wpm_first15min': float(np.nanmedian(per_talk)),
        'pooled_mean_wpm_first15min': float(np.nanmean(W[:, :90])),
        'per_talk_wpm_lt60': int((per_talk < 60).sum()), 'per_talk_wpm_gt250': int((per_talk > 250).sum()),
        'talks_with_both_tracks': len(both),
        'both_tracks_mean_wpm_manual': float(np.mean([m['wpm_whole_manual'] for m in both])) if both else None,
        'both_tracks_mean_wpm_auto': float(np.mean([m['wpm_whole_auto'] for m in both])) if both else None,
        'fetch_stats': FETCH_STATS, 'elapsed_s': t_sel, 'outputs': out_files,
    }
    json.dump(summary, open(os.path.join(a.out, f'summary{tag}.json'), 'w'), indent=1)
    log(json.dumps(summary, indent=1))

if __name__ == '__main__':
    main()
